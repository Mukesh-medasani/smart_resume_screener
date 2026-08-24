"""Smart Resume Screener — dependency-free local web application."""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DB_PATH = ROOT / "data" / "resume_screener.db"
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

SKILL_VOCABULARY = {
    "python", "java", "javascript", "typescript", "sql", "postgresql", "mysql",
    "sqlite", "react", "node.js", "node", "html", "css", "aws", "azure", "gcp",
    "docker", "kubernetes", "git", "rest", "api", "fastapi", "flask", "django",
    "machine learning", "data analysis", "pandas", "numpy", "excel", "power bi",
    "tableau", "agile", "scrum", "figma", "testing", "ci/cd", "linux",
}
DEGREE_PATTERN = re.compile(
    r"(?:b\.?s\.?|bachelor(?:'s)?|m\.?s\.?|master(?:'s)?|ph\.?d\.?|doctorate|"
    r"b\.tech|m\.tech|bca|mca|mba)[^\n,.]{0,100}", re.I)
YEAR_PATTERN = re.compile(r"\b(19\d{2}|20\d{2})\b")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def extract_pdf_text(raw: bytes) -> str:
    """Best-effort extraction for text PDFs without a third-party dependency.

    It handles common literal PDF text operands. Scanned/image-only PDFs need OCR
    before upload, which is intentionally kept out of this minimal application.
    """
    source = raw.decode("latin-1", errors="ignore")
    parts: list[str] = []
    for literal in re.findall(r"\((?:\\.|[^\\)])*\)\s*(?:Tj|'|\")", source):
        value = literal[1:literal.rfind(")")]
        value = re.sub(r"\\([nrtbf()\\])", lambda m: {"n": " ", "r": " ", "t": " ", "b": "", "f": "", "(": "(", ")": ")", "\\": "\\"}[m.group(1)], value)
        parts.append(value)
    for array in re.findall(r"\[(.*?)\]\s*TJ", source, flags=re.S):
        parts.extend(re.findall(r"\((?:\\.|[^\\)])*\)", array))
    text = " ".join(parts)
    return re.sub(r"\s+", " ", text).strip()


def extract_resume(text: str) -> dict[str, Any]:
    clean = normalise(text)
    skills = sorted(skill for skill in SKILL_VOCABULARY if re.search(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", clean))
    degrees = list(dict.fromkeys(m.group(0).strip() for m in DEGREE_PATTERN.finditer(text)))
    years = [int(y) for y in YEAR_PATTERN.findall(text)]
    current_year = datetime.now().year
    experience_years = 0
    if len(years) >= 2:
        experience_years = max(0, min(current_year, max(years)) - min(years))
    # Summarise sections, retaining source text for transparent review.
    experience_hits = len(re.findall(r"\b(experience|engineer|developer|analyst|intern|manager|worked)\b", clean))
    return {
        "skills": skills,
        "experience_years": experience_years,
        "experience_evidence": f"Found {experience_hits} experience-related terms; estimated from dates when available.",
        "education": degrees,
        "summary": re.sub(r"\s+", " ", text).strip()[:700],
    }


def keyword_match(job_description: str, resume: dict[str, Any]) -> dict[str, Any]:
    job = normalise(job_description)
    required = sorted(skill for skill in SKILL_VOCABULARY if re.search(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", job))
    available = set(resume["parsed"]["skills"])
    matched = [skill for skill in required if skill in available]
    missing = [skill for skill in required if skill not in available]
    coverage = len(matched) / max(1, len(required))
    years = resume["parsed"]["experience_years"]
    experience_points = min(years, 6) / 6
    score = round(max(1, min(10, 1 + 7 * coverage + 2 * experience_points)))
    explanation = (
        f"Matched {len(matched)} of {len(required)} detected job skills"
        f" ({', '.join(matched) or 'none'}). "
        f"Estimated experience: {years} year(s)."
    )
    if missing:
        explanation += f" Gaps: {', '.join(missing)}."
    return {"score": score, "justification": explanation, "matched_skills": matched, "missing_skills": missing, "method": "local fallback"}


def llm_match(job_description: str, resume: dict[str, Any], fallback: dict[str, Any]) -> dict[str, Any]:
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        return fallback
    prompt = {
        "role": "You are a fair recruitment assistant. Assess job-relevant evidence only. Do not infer protected characteristics.",
        "job_description": job_description,
        "candidate": resume["parsed"],
        "required_output": {"score": "integer 1-10", "justification": "brief evidence-based explanation", "matched_skills": ["string"], "missing_skills": ["string"]},
    }
    payload = json.dumps({
        "model": os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        "input": [{"role": "user", "content": [{"type": "input_text", "text": json.dumps(prompt)}]}],
        "text": {"format": {"type": "json_object"}},
    }).encode()
    request = urllib.request.Request("https://api.openai.com/v1/responses", data=payload, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.load(response)
        result = json.loads(body["output"][0]["content"][0]["text"])
        result["score"] = max(1, min(10, int(result["score"])))
        result["method"] = "LLM (OpenAI Responses API)"
        return result
    except (urllib.error.URLError, KeyError, ValueError, IndexError, json.JSONDecodeError) as exc:
        fallback["justification"] += f" LLM unavailable; used local scoring ({type(exc).__name__})."
        return fallback


def database() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS resumes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, candidate_name TEXT NOT NULL,
        source_filename TEXT NOT NULL, raw_text TEXT NOT NULL, parsed_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""")
    return conn


def parse_multipart(handler: SimpleHTTPRequestHandler) -> dict[str, dict[str, Any]]:
    """Parse the small upload form without relying on the removed ``cgi`` module."""
    content_type = handler.headers.get("Content-Type", "")
    match = re.search(r"boundary=([^;]+)", content_type)
    if not match:
        raise ValueError("Expected a multipart form upload.")
    boundary = match.group(1).strip().strip('"').encode()
    length = int(handler.headers.get("Content-Length", 0))
    raw = handler.rfile.read(length)
    fields: dict[str, dict[str, Any]] = {}
    for part in raw.split(b"--" + boundary)[1:-1]:
        part = part.strip(b"\r\n")
        if b"\r\n\r\n" not in part:
            continue
        headers, value = part.split(b"\r\n\r\n", 1)
        value = value.rstrip(b"\r\n")
        disposition = headers.decode("latin-1", errors="replace")
        name = re.search(r'\bname="([^"]+)"', disposition)
        if not name:
            continue
        filename = re.search(r'\bfilename="([^"]*)"', disposition)
        fields[name.group(1)] = {"value": value, "filename": filename.group(1) if filename else None}
    return fields


class AppHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def send_json(self, payload: Any, status: int = 200) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/api/resumes":
            with database() as conn:
                rows = conn.execute("SELECT id, candidate_name, source_filename, parsed_json, created_at FROM resumes ORDER BY id DESC").fetchall()
            self.send_json([{**dict(row), "parsed": json.loads(row["parsed_json"])} for row in rows])
            return
        if self.path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self) -> None:
        if self.path == "/api/resumes":
            return self.upload_resume()
        if self.path == "/api/match":
            return self.match_resumes()
        self.send_json({"error": "Not found"}, 404)

    def upload_resume(self) -> None:
        if int(self.headers.get("Content-Length", 0)) > MAX_UPLOAD_BYTES:
            return self.send_json({"error": "File is too large (limit: 5 MB)."}, 413)
        try:
            form = parse_multipart(self)
            name = form.get("candidate_name", {}).get("value", b"").decode("utf-8", errors="replace").strip()
            file_item = form["resume"]
            filename = Path(file_item["filename"] or "resume.txt").name
            raw = file_item["value"]
            if not name or not raw:
                raise ValueError("Candidate name and resume file are required.")
            if filename.lower().endswith(".pdf"):
                text = extract_pdf_text(raw)
            else:
                text = raw.decode("utf-8", errors="replace")
            if not text.strip():
                raise ValueError("No readable text found. For scanned PDFs, upload OCR-extracted text.")
            parsed = extract_resume(text)
            with database() as conn:
                cursor = conn.execute("INSERT INTO resumes(candidate_name, source_filename, raw_text, parsed_json, created_at) VALUES (?, ?, ?, ?, ?)", (name, filename, text, json.dumps(parsed), now()))
            self.send_json({"id": cursor.lastrowid, "candidate_name": name, "parsed": parsed}, 201)
        except (KeyError, ValueError, TypeError) as exc:
            self.send_json({"error": str(exc)}, 400)

    def match_resumes(self) -> None:
        try:
            size = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(size))
            job = str(body.get("job_description", "")).strip()
            minimum = int(body.get("minimum_score", 6))
            if not job:
                raise ValueError("A job description is required.")
            with database() as conn:
                rows = conn.execute("SELECT id, candidate_name, source_filename, parsed_json FROM resumes").fetchall()
            results = []
            for row in rows:
                resume = {**dict(row), "parsed": json.loads(row["parsed_json"])}
                local = keyword_match(job, resume)
                result = llm_match(job, resume, local)
                results.append({"id": row["id"], "candidate_name": row["candidate_name"], "source_filename": row["source_filename"], **result})
            results.sort(key=lambda candidate: candidate["score"], reverse=True)
            self.send_json({"shortlisted": [item for item in results if item["score"] >= minimum], "all_candidates": results})
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self.send_json({"error": str(exc)}, 400)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Smart Resume Screener")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    database().close()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), AppHandler)
    print(f"Smart Resume Screener running at http://127.0.0.1:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()

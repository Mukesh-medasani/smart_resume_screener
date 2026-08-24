# Smart Resume Screener

A small, runnable recruiting-screening application built for the assignment. It accepts PDF or text resumes, extracts skills/experience/education, stores parsed records in SQLite, compares them to a job description, and presents a ranked shortlist with evidence-based reasoning.

## Run it

Requirements: Python 3.10+ and the single required PDF parsing package.

```bash
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:8000`. Use `python app.py --port 8080` to choose a port.

### Optional LLM configuration

The project runs fully without an API key using a deterministic, transparent skills-and-experience scorer. To enable semantic LLM assessment, set these environment variables in your terminal (never commit them):

```bash
OPENAI_API_KEY=your_key_here
OPENAI_MODEL=gpt-4.1-mini
python app.py
```

`config.example.json` documents the placeholders only; it is not read by the app and contains no secrets.

Text-based PDFs are parsed with the lightweight `pypdf` package. Some PDF templates store letters separately; the app repairs this before extracting skills. Image-only/scanned PDFs still require OCR first; upload the extracted `.txt` file in that case.

## Features and API

- Dashboard for uploads, parsed-candidate review, job-description entry, and shortlist results.
- `POST /api/resumes` — multipart fields: `candidate_name`, `resume` (`.pdf` or `.txt`).
- `GET /api/resumes` — stored candidates and parsed data.
- `POST /api/match` — JSON: `job_description`, optional `minimum_score` (1–10).
- SQLite database at `data/resume_screener.db`, created at first run and excluded from Git.

## Architecture

```text
Browser dashboard
     │ HTTP
Python stdlib server (app.py)
 ├── upload + PDF/text extraction → structured resume JSON → SQLite
 └── job description + candidate JSON → OpenAI LLM (optional)
                                      └→ local transparent scorer (fallback)
                                                │
                                          ranked shortlist
```

The local extractor detects a deliberately concise, editable skills vocabulary, education credentials, date-based experience estimates, and a source-text summary. The fallback scorer weights detected job-skill coverage (70%) and experience (20%), maps the result to 1–10, and always lists skill gaps. This makes the application useful even without external services and makes its baseline decision auditable.

## LLM prompt design

When `OPENAI_API_KEY` is present, the app sends the job description and structured candidate profile in a JSON prompt. Its instructions are:

> You are a fair recruitment assistant. Assess job-relevant evidence only. Do not infer protected characteristics. Return JSON with an integer score from 1–10, a brief evidence-based justification, matched skills, and missing skills.

The response is constrained to JSON, the score is bounded to 1–10, and any API/network/format failure safely falls back to local scoring. The screen is a decision-support tool: a human should make the final hiring decision and review original resumes.

## Repository hygiene

Only one necessary dependency (`pypdf`) is declared for PDF support. No `.env`, database data, build outputs, editor folders, or `node_modules` are included. The supplied `.gitignore` enforces this. Before submitting, initialize a Git repository, commit the source files, push the `main` branch to a public GitHub repository, and verify the app starts from a clean clone.

## Suggested demo flow

1. Start the app and open the dashboard.
2. Upload two or three sample text/PDF resumes.
3. Show the extracted skills, experience, and education.
4. Paste a job description, choose a threshold, and generate the shortlist.
5. Explain the score, matched skills, gaps, and whether LLM or local scoring was used.

## DEMO VIDEO
 demo video link: [DEMO VIDEO](https://youtu.be/1PcNIZcg1Jo)

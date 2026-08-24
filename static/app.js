const byId = (id) => document.getElementById(id);
const escapeHtml = (value) => String(value).replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));

async function loadCandidates() {
  const response = await fetch('/api/resumes');
  const candidates = await response.json();
  byId('candidates').innerHTML = candidates.length ? candidates.map(c => `<article><strong>${escapeHtml(c.candidate_name)}</strong><span>${escapeHtml(c.source_filename)}</span><p>Skills: ${escapeHtml(c.parsed.skills.join(', ') || 'none detected')} · Experience: ${c.parsed.experience_years} years</p><p>Education: ${escapeHtml(c.parsed.education.join('; ') || 'not detected')}</p></article>`).join('') : '<p>No candidates stored yet.</p>';
}

byId('upload-form').addEventListener('submit', async (event) => {
  event.preventDefault(); const target = byId('upload-message'); target.textContent = 'Extracting…';
  const response = await fetch('/api/resumes', {method: 'POST', body: new FormData(event.target)});
  const data = await response.json();
  target.textContent = response.ok ? `Saved ${data.candidate_name}.` : data.error;
  if (response.ok) { event.target.reset(); loadCandidates(); }
});

byId('match-form').addEventListener('submit', async (event) => {
  event.preventDefault(); const form = new FormData(event.target); byId('results').textContent = 'Matching candidates…';
  const response = await fetch('/api/match', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(Object.fromEntries(form))});
  const data = await response.json();
  if (!response.ok) { byId('results').textContent = data.error; return; }
  byId('results').innerHTML = data.shortlisted.length ? data.shortlisted.map(c => `<article class="result"><div><strong>${escapeHtml(c.candidate_name)}</strong><span>${escapeHtml(c.source_filename)}</span></div><b>${c.score}/10</b><p>${escapeHtml(c.justification)}</p><small>${escapeHtml(c.method)}</small></article>`).join('') : '<p>No candidates meet the chosen threshold.</p>';
});
loadCandidates();

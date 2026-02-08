const API = 'http://127.0.0.1:8000/api';
const $ = (id) => document.getElementById(id);
let generation = 0;

async function fetchJSON(path, options) {
  const response = await fetch(API + path, options);
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      typeof data.detail === 'string'
        ? data.detail
        : 'Local service request failed.',
    );
  return data;
}

async function displayJob(job, current) {
  const deadline = Date.now() + 90000;
  while (
    job.status === 'pending' &&
    generation === current &&
    Date.now() < deadline
  ) {
    $('message').textContent =
      'Reading public history… You can close this popup and return later.';
    await new Promise((resolve) => setTimeout(resolve, 1500));
    job = await fetchJSON('/analyses/' + job.job_id);
  }
  if (generation !== current) return;
  if (job.status === 'error') throw new Error(job.message);
  if (!job.report) {
    $('message').textContent =
      'Still collecting. Reopen the popup later to resume.';
    return;
  }
  const r = job.report,
    s = r.scoring;
  $('message').textContent =
    `${r.username} · ${r.pool} · ${s.score === null ? s.state.replaceAll('_', ' ') : 'Experimental reference percentile'}`;
  $('score').textContent = s.score === null ? 'No score' : `${s.score} / 100`;
  $('coverage').textContent =
    `${r.coverage.games} games · ${r.coverage.eligible_clock_moves} usable clock observations. Data before ${new Date(r.feature_cutoff_at * 1000).toLocaleDateString()}.`;
  $('open').href =
    'http://127.0.0.1:3000/?report=' + encodeURIComponent(job.job_id);
  $('open').hidden = false;
}

$('form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const current = ++generation;
  $('submit').disabled = true;
  $('result').hidden = false;
  $('score').textContent = '';
  $('coverage').textContent = '';
  $('open').hidden = true;
  $('message').textContent = 'Connecting to the local service…';
  try {
    const username = $('username').value.trim(),
      pool = $('pool').value;
    const job = await fetchJSON('/analyses', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, pool }),
    });
    await chrome.storage.local.set({
      pending: { job_id: job.job_id, username, pool },
    });
    await displayJob(job, current);
  } catch (e) {
    $('message').textContent =
      e.message || 'Start the local Fairplay Lab service, then retry.';
  } finally {
    if (generation === current) $('submit').disabled = false;
  }
});

(async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  let profile = null;
  try {
    const url = new URL(tab.url);
    if (
      url.protocol === 'https:' &&
      ['www.chess.com', 'chess.com'].includes(url.hostname)
    )
      profile = url.pathname.match(/^\/member\/([a-zA-Z0-9_-]+)\/?$/)?.[1];
  } catch {}
  if (profile) $('username').value = profile;
  const { pending } = await chrome.storage.local.get('pending');
  if (
    pending &&
    (!profile || pending.username.toLowerCase() === profile.toLowerCase())
  ) {
    const current = ++generation;
    $('username').value = pending.username;
    $('pool').value = pending.pool;
    $('result').hidden = false;
    $('submit').disabled = true;
    try {
      await displayJob(await fetchJSON('/analyses/' + pending.job_id), current);
    } catch {
      $('message').textContent =
        'Previous report unavailable. Start the local service and analyze again.';
    } finally {
      $('submit').disabled = false;
    }
  }
})().catch(() => {
  $('result').hidden = false;
  $('message').textContent = 'Enter a username to review its public history.';
});

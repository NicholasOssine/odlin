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

const WITHOUT_SCORE = {
  model_not_trained: 'No model yet',
  insufficient_data: 'Not enough games',
  insufficient_reference: 'No peer group',
  unsupported_pool: 'No model yet',
  research_cohort_account: 'Held out for research',
};

async function displayJob(job, current) {
  const deadline = Date.now() + 90000;
  while (
    job.status === 'pending' &&
    generation === current &&
    Date.now() < deadline
  ) {
    $('word').textContent = 'Reading games';
    $('message').textContent = 'You can close this popup and come back.';
    await new Promise((resolve) => setTimeout(resolve, 1500));
    job = await fetchJSON('/analyses/' + job.job_id);
  }
  if (generation !== current) return;
  if (job.status === 'error') throw new Error(job.message);
  if (!job.report) {
    $('word').textContent = 'Still reading';
    $('message').textContent = 'Reopen the popup to pick it up.';
    return;
  }
  const r = job.report,
    s = r.scoring;
  $('score').textContent = s.score === null ? '—' : Math.round(s.score);
  $('score').dataset.tone =
    s.score === null
      ? 'none'
      : s.score >= 95
        ? 'high'
        : s.score >= 75
          ? 'watch'
          : 'good';
  $('word').textContent =
    s.score === null
      ? WITHOUT_SCORE[s.state] || 'No rank'
      : s.score >= 95
        ? 'Highly unusual'
        : s.score >= 75
          ? 'Unusual'
          : 'Typical';
  $('message').textContent =
    `${r.username}, ${r.coverage.games} rated ${r.pool} games`;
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
  $('open').hidden = true;
  $('word').textContent = 'Connecting';
  $('message').textContent = '';
  try {
    const username = $('username').value.trim();
    const job = await fetchJSON('/analyses', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username }),
    });
    await chrome.storage.local.set({
      pending: { job_id: job.job_id, username },
    });
    await displayJob(job, current);
  } catch (e) {
    $('word').textContent = 'Not read';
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
    $('result').hidden = false;
    $('submit').disabled = true;
    try {
      await displayJob(await fetchJSON('/analyses/' + pending.job_id), current);
    } catch {
      $('word').textContent = 'Not read';
      $('message').textContent = 'Start the local service and check again.';
    } finally {
      $('submit').disabled = false;
    }
  }
})().catch(() => {
  $('result').hidden = false;
  $('message').textContent = 'Enter a username to read its public history.';
});

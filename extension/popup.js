const API = 'http://127.0.0.1:8000/api';
const $ = (id) => document.getElementById(id);
const { tone, word, summarize } = FairplayVerdict;
const SITE = { 'chess.com': 'Chess.com', lichess: 'Lichess' };
let generation = 0;
let paired = null;
let looked = null;
let looking = false;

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

function render() {
  const entry = looking ? looked : paired;
  const ready = entry?.status === 'ready';
  const auto = $('auto').checked;
  $('find').setAttribute('aria-expanded', String(looking));
  $('find').setAttribute(
    'aria-label',
    looking ? 'Back to your opponent' : 'Look up a player',
  );
  $('find').title = $('find').getAttribute('aria-label');
  $('lookup').hidden = !looking;
  $('plate').hidden = looking;
  $('score').textContent = !ready
    ? ''
    : entry.score === null
      ? '—'
      : String(entry.score);
  $('score').dataset.tone = ready ? tone(entry.score) : 'none';
  $('word').textContent = ready
    ? word(entry.score, entry.state)
    : entry?.status === 'pending'
      ? 'Reading games'
      : entry?.status === 'error'
        ? 'Not read'
        : looking
          ? 'Look up a player'
          : auto
            ? 'Waiting for a game'
            : 'Automatic checks are off';
  $('note').textContent = ready
    ? `${entry.games} rated ${entry.pool} games`
    : entry?.status === 'error'
      ? entry.message || 'Start the local FoulPlay.ai service, then retry.'
      : entry?.note || '';
  $('open').hidden = !ready;
  if (ready)
    $('open').href =
      'http://127.0.0.1:3000/?report=' + encodeURIComponent(entry.job_id);
  $('plate').classList.toggle('empty', !paired);
  $('initial').textContent = paired
    ? paired.username.slice(0, 1).toUpperCase()
    : '';
  $('name').textContent = paired ? paired.username : 'Opponent';
  $('where').textContent = paired ? SITE[paired.platform] || '' : '';
  $('board').classList.toggle('reading', entry?.status === 'pending');
  $('caveat').hidden = !(ready && entry.score !== null);
}

async function displayJob(job, current, username) {
  const deadline = Date.now() + 90000;
  while (
    job.status === 'pending' &&
    generation === current &&
    Date.now() < deadline
  ) {
    looked = {
      status: 'pending',
      username,
      note: 'You can close this and come back.',
    };
    render();
    await new Promise((resolve) => setTimeout(resolve, 1500));
    job = await fetchJSON('/analyses/' + job.job_id);
  }
  if (generation !== current) return;
  if (job.status === 'pending') {
    looked = {
      status: 'pending',
      username,
      note: 'Still reading. Reopen to pick it up.',
    };
    render();
    return;
  }
  await chrome.storage.local.remove('pending');
  looked = summarize(job);
  render();
}

$('auto').addEventListener('change', () => {
  chrome.storage.local.set({ auto: $('auto').checked });
  render();
});

$('find').addEventListener('click', () => {
  looking = !looking;
  render();
  if (looking) $('username').focus();
});

$('lookup').addEventListener('submit', async (e) => {
  e.preventDefault();
  const current = ++generation;
  const username = $('username').value.trim();
  $('submit').disabled = true;
  looked = { status: 'pending', username };
  render();
  try {
    const job = await fetchJSON('/analyses', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username }),
    });
    await chrome.storage.local.set({
      pending: { job_id: job.job_id, username },
    });
    await displayJob(job, current, username);
  } catch (error) {
    if (generation === current) {
      looked = { status: 'error', message: error.message };
      render();
    }
  } finally {
    if (generation === current) $('submit').disabled = false;
  }
});

render();
(async () => {
  const { auto = true } = await chrome.storage.local.get('auto');
  $('auto').checked = auto;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const slot = `tab:${tab.id}`;
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'session' && slot in changes) {
      paired = changes[slot].newValue || null;
      render();
    }
  });
  paired = (await chrome.storage.session.get(slot))[slot] || null;
  render();
  if (paired && paired.status !== 'ready')
    chrome.runtime.sendMessage({ type: 'resume', tab: tab.id }).catch(() => {});
  try {
    const url = new URL(tab.url);
    if (
      url.protocol === 'https:' &&
      ['www.chess.com', 'chess.com'].includes(url.hostname)
    )
      $('username').value =
        url.pathname.match(/^\/member\/([a-zA-Z0-9_-]+)\/?$/)?.[1] || '';
  } catch {}
  const { pending } = await chrome.storage.local.get('pending');
  if (!pending) return;
  const job = await fetchJSON('/analyses/' + pending.job_id).catch(() => null);
  if (job?.status !== 'pending') return chrome.storage.local.remove('pending');
  $('username').value = pending.username;
  if (!paired) looking = true;
  $('submit').disabled = true;
  const current = ++generation;
  try {
    await displayJob(job, current, pending.username);
  } catch {
    looked = {
      status: 'error',
      message: 'Start the local service and check again.',
    };
    render();
  } finally {
    if (generation === current) $('submit').disabled = false;
  }
})().catch(() => render());

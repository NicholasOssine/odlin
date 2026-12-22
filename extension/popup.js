const API = 'http://127.0.0.1:8000/api';
const $ = (id) => document.getElementById(id);
const { tone, word } = OdlinVerdict;
const { tone, word, summarize } = OdlinVerdict;
const SITE = { 'chess.com': 'Chess.com', lichess: 'Lichess' };
const STAGES = [
  'Fetching account history…',
  'Loading recent games…',
  'Comparing with similar players…',
];
let tab = null;
let context = null;
let entry = null;
let stageTimer = 0;
let stageIndex = 0;
const MARK_STATES = ['state-idle', 'state-detected', 'state-analyzing', 'state-complete'];

function sendRuntime(message) {
  try {
    const request = chrome.runtime.sendMessage(message);
    request?.catch?.(() => {});
} catch {}
}

function platformFromURL(url) {
  try {
    const host = new URL(url).hostname.replace(/^www\./, '');
    return host === 'chess.com' ? 'chess.com' : host === 'lichess.org' ? 'lichess' : null;
  } catch { return null; }
}

function fallbackContext(url, platform) {
  if (!platform) return null;
  try {
    const path = new URL(url).pathname;
    const profile = platform === 'chess.com'
      ? /^\/member\/([A-Za-z0-9_-]{2,50})(?:\/|$)/i.exec(path)
      : /^\/@\/([A-Za-z0-9_-]{2,50})(?:\/|$)/i.exec(path);
    if (profile) return { kind: 'profile', platform, player: { platform, username: profile[1] } };
    const game = OdlinPairing.boardPath(platform, path);
    return { kind: game ? 'game' : 'idle', platform };
  } catch { return { kind: 'idle', platform }; }
}

function currentEntry() {
  if (!entry || !context) return null;
  if (context.kind === 'profile') {
    return entry.username?.toLowerCase() === context.player?.username?.toLowerCase() ? entry : null;
  }
  return context.kind === 'game' && entry.origin !== 'profile' ? entry : null;
}

function setPlayer(player) {
  const username = player.username || 'Unknown player';
  $('name').textContent = username;
  $('initial').textContent = username.slice(0, 1).toUpperCase();
  const avatar = player.avatar;
  $('avatar').hidden = !avatar;
  if (avatar) $('avatar').src = avatar;
  $('title').hidden = !player.title;
  $('title').textContent = player.title || '';
  const strength = [player.rating, player.pool && titleCase(player.pool)].filter(Boolean).join(' ');
  $('playerMeta').textContent = [SITE[player.platform], strength].filter(Boolean).join(' · ');
}

const titleCase = (value) => value[0].toUpperCase() + value.slice(1);

function showOnly(id) {
  $('contextState').hidden = id !== 'contextState';
  $('analysis').hidden = id === 'contextState';
  $('pending').hidden = id !== 'pending';
  $('result').hidden = id !== 'result';
  $('failure').hidden = id !== 'failure';
}

function setMarkState(state) {
  const className = `state-${state}`;
  for (const mark of document.querySelectorAll('.brand-mark')) {
    mark.classList.remove(...MARK_STATES);
    mark.classList.add(className);
  }
}

function setContextState(heading, copy, supported, detected = '') {
  showOnly('contextState');
  setMarkState(supported ? 'detected' : 'idle');
  $('contextHeading').textContent = heading;
  $('contextCopy').textContent = copy;
  $('detectedSite').textContent = detected;
  
}

function startStages() {
  if (stageTimer) return;
  stageIndex = 0;
  $('stageText').textContent = STAGES[stageIndex];
  stageTimer = setInterval(() => {
    const stage = $('stageText');
    stage.classList.add('fade');
    setTimeout(() => {
      stageIndex = Math.min(stageIndex + 1, STAGES.length - 1);
      $('stageText').textContent = STAGES[stageIndex];
      stage.classList.remove('fade');
    }, 150);
    if (stageIndex === STAGES.length - 1) stopStages();
  }, 1800);
}

function stopStages() {
  clearInterval(stageTimer);
  stageTimer = 0;
}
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
      ? entry.message || 'Start the local Odlin service, then retry.'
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

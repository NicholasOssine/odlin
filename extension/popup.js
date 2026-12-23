const $ = (id) => document.getElementById(id);
const { tone, word, measurement, SITE_URL } = OdlinVerdict;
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

function renderResult(item) {
  showOnly('result');
  setMarkState('complete');
  stopStages();
  const score = item.score;
  const scored = score !== null;
  $('result').dataset.tone = tone(score);
  $('riskWord').textContent = word(score, item.state);
  $('score').hidden = !scored;
  $('scale').hidden = !scored;
  $('scoreValue').textContent = scored ? String(score) : '—';
  $('marker').style.left = `${scored ? score : 0}%`;
  const games = item.games ? `Based on ${item.games} ${item.pool === 'blitz' ? 'Blitz' : 'Rapid'} games` : '';
  $('interpretation').textContent = scored ? [games, 'compared with similar ratings'].filter(Boolean).join(', ') : measurement(score, item.pool, item.state);
  const cues = scored ? item.cues || [] : [];
  $('cues').hidden = cues.length === 0;
  $('cues').replaceChildren(...cues.map((cue) => {
    const row = document.createElement('li');
    for (const text of [cue.label, cue.direction === 'raises' ? 'Raised the score' : 'Lowered the score']) {
      const cell = document.createElement('span');
      cell.textContent = text;
      row.append(cell);
    }
    return row;
  }));
  const query = { report: item.job_id, player: item.username, platform: item.platform, pool: item.pool };
  $('open').href = `${SITE_URL}/?${new URLSearchParams(query)}`;
}

function render() {
  const platform = context?.platform || platformFromURL(tab?.url);
  const supported = Boolean(platform);
  const games = $('auto').checked;
  const profiles = $('autoProfiles').checked;
  const kind = context?.kind;
  const on = kind === 'profile' ? profiles : kind === 'game' ? games : games || profiles;
  const item = currentEntry();

  $('siteChip').classList.toggle('supported', supported && on);
  $('siteChip').querySelector('span').textContent = supported ? SITE[platform] : 'Inactive here';

  if ((!item || !on) && Number.isInteger(tab?.id)) sendRuntime({ type: 'paintContext', tab: tab.id, context, enabled: on });

  if (!supported) {
    stopStages();
    return setContextState('Not a chess site', 'Open Chess.com or Lichess to start using Odlin.', false);
  }
  if (!on) {
    stopStages();
    const heading = kind === 'profile' ? 'Profile checks are off' : kind === 'game' ? 'Game checks are off' : 'Odlin is off';
    return setContextState(heading, 'Turn the switch on below to check players here.', false, `${SITE[platform]} detected`);
  }
  if (!item) {
    stopStages();
    return setContextState('Ready to analyze', "Start a game or visit a player's profile.", true, `${SITE[platform]} detected`);
  }

  const seen = context?.player;
  setPlayer({
    ...item,
    avatar: item.avatar || seen?.avatar,
    rating: item.rating || seen?.rating,
    title: item.title || seen?.title,
  });
  if (item.status === 'pending') {
    showOnly('pending');
    setMarkState('analyzing');
    $('pendingHeading').textContent = item.origin === 'profile' ? 'Analyzing this player' : 'Analyzing your opponent';
    return startStages();
  }
  if (item.status === 'ready') return renderResult(item);
  stopStages();
  showOnly('failure');
  setMarkState('detected');
  $('failureCopy').textContent = item.message || 'The account could not be analyzed right now.';
}

let theme = null;
function applyTheme() {
  const shown = theme || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
  document.documentElement.dataset.theme = shown;
  $('themeToggle').setAttribute('aria-label', shown === 'dark' ? 'Switch to light' : 'Switch to dark');
}
applyTheme();
chrome.storage.local.get('theme').then((values) => { theme = values.theme || null; applyTheme(); }).catch(() => {});
$('themeToggle').addEventListener('click', async () => {
  theme = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
  applyTheme();
  await chrome.storage.local.set({ theme });
});

$('analyzeElsewhere').href = `${SITE_URL}/`;
$('avatar').addEventListener('error', () => { $('avatar').hidden = true; });
$('auto').addEventListener('change', async () => {
  await chrome.storage.local.set({ auto: $('auto').checked });
  render();
});
$('autoProfiles').addEventListener('change', async () => {
  await chrome.storage.local.set({ autoProfiles: $('autoProfiles').checked });
  render();
});
$('retry').addEventListener('click', () => {
  if (Number.isInteger(tab?.id)) sendRuntime({ type: 'resume', tab: tab.id });
  if (entry) entry = { ...entry, status: 'pending' };
  render();
});

(async () => {
  [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) {
    context = null;
    render();
    return;
  }
  const platform = platformFromURL(tab?.url);
  const keys = [`tab:${tab.id}`, `context:${tab.id}`];
  const [settings, session] = await Promise.all([
    chrome.storage.local.get(['auto', 'autoProfiles']),
    chrome.storage.session.get(keys),
  ]);
  $('auto').checked = settings.auto !== false;
  $('autoProfiles').checked = settings.autoProfiles !== false;
  entry = session[keys[0]] || null;
  context = session[keys[1]] || fallbackContext(tab?.url, platform);

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'session') {
      if (changes[keys[0]]) entry = changes[keys[0]].newValue || null;
      if (changes[keys[1]]) context = changes[keys[1]].newValue || context;
    }
    if (area === 'local') {
      if (changes.auto) $('auto').checked = changes.auto.newValue !== false;
      if (changes.autoProfiles) $('autoProfiles').checked = changes.autoProfiles.newValue !== false;
    }
    render();
  });

  render();
  if (entry?.status === 'pending' || entry?.status === 'error') sendRuntime({ type: 'resume', tab: tab.id });
})().catch(() => {
  entry = null;
  context = null;
  setContextState('Odlin is ready', 'Open Chess.com or Lichess to start using Odlin.', false);
});

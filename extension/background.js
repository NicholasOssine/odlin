importScripts('verdict.js', 'pairing.js', 'icon.js');

const API = OdlinVerdict.API_URL;
const BADGE = { good: '#00c853', mixed: '#ffc400', high: '#ff1f3d', none: '#6b716c' };
const PLATFORMS = ['chess.com', 'lichess'];
const NAME = /^[A-Za-z0-9_-]{2,50}$/;
const POLL = 1500;
const DEADLINE = 180000;
const FRESH = 3600000;

const shown = new Map();
const contexts = new Map();
const following = new Set();

const slot = (tab) => `tab:${tab}`;
const contextSlot = (tab) => `context:${tab}`;
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function fetchJSON(path, options) {
  let response;
  try {
    response = await fetch(API + path, { ...options, credentials: 'include' });
  } catch {
    throw new Error('Odlin could not be reached. Check your connection and try again.');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw new Error(typeof data?.detail === 'string' ? data.detail : 'Odlin could not finish this request. Try again in a minute.');
  return data;
}

function paint(tab, entry) {
  const { tone, word } = OdlinVerdict;
  const ready = entry.status === 'ready';
  const text = entry.status === 'pending' ? '…' : ready && entry.score !== null ? String(entry.score) : '–';
  if (entry.origin === 'profile' ? paused.profile : paused.game) return paintContext(tab, null, false);
  const title = entry.status === 'pending' ? `Reading ${entry.username}` : ready ? `${entry.username} · ${word(entry.score, entry.state)}` : entry.message || 'Not read';
  const badgeTone = ready ? tone(entry.score) : 'none';
  const toned = badgeTone !== 'none';
  const quiet = () => {};
  chrome.action.setBadgeText({ tabId: tab, text }).catch(quiet);
  chrome.action.setBadgeBackgroundColor({ tabId: tab, color: BADGE[badgeTone] }).catch(quiet);
  chrome.action.setBadgeTextColor({ tabId: tab, color: toned ? '#0f151d' : '#e8eef6' }).catch(quiet);
  chrome.action.setTitle({ tabId: tab, title }).catch(quiet);
  paintIcon(tab, entry.status === 'pending' ? 'active' : toned ? badgeTone : 'supported');
}

const paused = { game: false, profile: false };
function readSwitches() {
  return chrome.storage.local.get(['auto', 'autoProfiles']).then(({ auto = true, autoProfiles = true }) => {
    paused.game = !auto;
    paused.profile = !autoProfiles;
  });
}
const enabledFor = (context) => (context?.kind === 'profile' ? !paused.profile : context?.kind === 'game' ? !paused.game : !(paused.game && paused.profile));
void readSwitches().catch(() => {});
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local' || !(changes.auto || changes.autoProfiles)) return;
  void readSwitches().then(() => {
    for (const [tab, context] of contexts) paintContext(tab, context, enabledFor(context));
  });
});

function paintContext(tab, context, enabled = true) {
  if (!enabled) {
    chrome.action.setBadgeText({ tabId: tab, text: '' }).catch(() => {});
    chrome.action.setTitle({ tabId: tab, title: 'Odlin · Checks are off here' }).catch(() => {});
    return paintIcon(tab, 'unsupported');
  }
  const entry = shown.get(tab);
  if (context?.kind === 'game' && entry && entry.origin !== 'profile') return paint(tab, entry);
  const supported = Boolean(context?.platform);
  chrome.action.setBadgeText({ tabId: tab, text: '' }).catch(() => {});
  chrome.action.setTitle({ tabId: tab, title: supported ? 'Odlin · Ready to analyze' : 'Odlin · Available on Chess.com and Lichess' }).catch(() => {});
  paintIcon(tab, supported ? 'supported' : 'unsupported');
}

function show(tab, entry) {
  shown.set(tab, entry);
  chrome.storage.session.set({ [slot(tab)]: entry }).catch(() => {});
  paint(tab, entry);
  chrome.tabs.sendMessage(tab, { type: 'analysisState', entry }).catch(() => {});
}

function settle(tab, key, fields) {
  const entry = shown.get(tab);
  if (entry?.key !== key) return false;
  const merged = { ...entry, ...fields };
  for (const field of ['avatar', 'title', 'rating']) {
    if (merged[field] == null && entry[field] != null) merged[field] = entry[field];
  }
  show(tab, merged);
  return true;
}

async function restore(tab) {
  if (!shown.has(tab)) {
    const entry = (await chrome.storage.session.get(slot(tab)))[slot(tab)];
    if (entry && !shown.has(tab)) shown.set(tab, entry);
  }
  return shown.get(tab) || null;
}

async function follow(tab, key, job) {
  const id = `${tab}|${key}`;
  if (following.has(id)) return;
  following.add(id);
  try {
    const deadline = Date.now() + DEADLINE;
    while (job.status === 'pending' && Date.now() < deadline) {
      await pause(POLL);
      if (shown.get(tab)?.key !== key) return;
      job = await fetchJSON('/analyses/' + job.job_id);
    }
    settle(tab, key, job.status === 'pending' ? { job_id: job.job_id } : OdlinVerdict.summarize(job, shown.get(tab)?.speed));
  } catch (error) {
    settle(tab, key, { status: 'error', message: error.message });
  } finally {
    following.delete(id);
  }
}

async function submit(tab, entry) {
  try {
    const job = await fetchJSON('/analyses', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: entry.username, platform: entry.platform }),
    });
    if (settle(tab, entry.key, { job_id: job.job_id })) await follow(tab, entry.key, job);
  } catch (error) {
    settle(tab, entry.key, { status: 'error', message: error.message });
  }
}

async function resume(tab) {
  const entry = await restore(tab);
  if (!entry) return;
  paint(tab, entry);
  chrome.tabs.sendMessage(tab, { type: 'analysisState', entry }).catch(() => {});
  if (entry.status === 'error' || (entry.status === 'pending' && !entry.job_id)) {
    const retry = { ...entry, status: 'pending', at: Date.now() };
    show(tab, retry);
    return submit(tab, retry);
  }
  if (entry.status === 'pending') return follow(tab, entry.key, { job_id: entry.job_id, status: 'pending' });
}

async function assess(tab, pairing, options = {}) {
  await readSwitches();
  if (options.kind === 'profile' ? paused.profile && !options.manual : paused.game) return;
  const key = OdlinPairing.pairingKey(pairing);
  const current = await restore(tab);
  const speed = ['rapid', 'blitz'].includes(pairing.speed) ? pairing.speed : null;
  if (current?.key === key && !(current.status === 'ready' && Date.now() - current.at > FRESH)) {
    if (speed !== (current.speed || null)) {
      const next = { ...current, speed, origin: options.kind || current.origin };
      show(tab, next);
      if (next.status === 'ready') return follow(tab, key, { job_id: next.job_id, status: 'pending' });
    }
    if (current.origin === 'profile' && !options.manual && options.kind === 'game') show(tab, { ...shown.get(tab), origin: 'game' });
    return resume(tab);
  }
  const entry = {
    key,
    platform: pairing.platform,
    username: pairing.username,
    avatar: pairing.avatar || null,
    rating: pairing.rating || null,
    title: pairing.title || null,
    origin: options.kind || 'game',
    speed,
    status: 'pending',
    at: Date.now(),
  };
  show(tab, entry);
  await submit(tab, entry);
}

chrome.runtime.onMessage.addListener((message, sender) => {
  const tab = sender.tab?.id;
  if (message?.type === 'pairing' && tab !== undefined && PLATFORMS.includes(message.platform) && NAME.test(message.username || '')) {
    void assess(tab, message, { kind: 'game' });
  } else if (message?.type === 'pageContext' && tab !== undefined && PLATFORMS.includes(message.context?.platform)) {
    const context = message.context;
    contexts.set(tab, context);
    chrome.storage.session.set({ [contextSlot(tab)]: context }).catch(() => {});
    void readSwitches().then(() => {
      paintContext(tab, context, enabledFor(context));
      if (context.kind === 'profile' && !paused.profile && NAME.test(context.player?.username || '')) void assess(tab, context.player, { kind: 'profile' });
    });
  } else if (message?.type === 'analyzeProfile' && tab !== undefined && PLATFORMS.includes(message.player?.platform) && NAME.test(message.player?.username || '')) {
    void assess(tab, message.player, { kind: 'profile', manual: true });
  } else if (message?.type === 'resume' && !sender.tab && Number.isInteger(message.tab)) {
    void resume(message.tab);
  } else if (message?.type === 'paintContext' && !sender.tab && Number.isInteger(message.tab)) {
    paintContext(message.tab, message.context, message.enabled !== false);
  }
});

chrome.runtime.onInstalled.addListener(async ({ reason }) => {
  if (reason !== 'install' && reason !== 'update') return;
  for (const scripts of chrome.runtime.getManifest().content_scripts) {
    const tabs = await chrome.tabs.query({ url: scripts.matches });
    for (const tab of tabs) chrome.scripting.executeScript({ target: { tabId: tab.id }, files: scripts.js }).catch(() => {});
  }
});

chrome.tabs.onRemoved.addListener((tab) => {
  shown.delete(tab);
  contexts.delete(tab);
  chrome.storage.session.remove(slot(tab)).catch(() => {});
  chrome.storage.session.remove(contextSlot(tab)).catch(() => {});
});

function platformFromURL(value) {
  try {
    const host = new URL(value).hostname.replace(/^www\./, '');
    return host === 'chess.com' ? 'chess.com' : host === 'lichess.org' ? 'lichess' : null;
  } catch { return null; }
}

chrome.tabs.onUpdated.addListener((tab, change) => {
  if (!change.url) return;
  const platform = platformFromURL(change.url);
  const board = platform && OdlinPairing.boardPath(platform, new URL(change.url).pathname);
  const context = platform ? { kind: board ? 'game' : 'idle', platform } : null;
  contexts.set(tab, context);
  chrome.storage.session.set({ [contextSlot(tab)]: context }).catch(() => {});
  void restore(tab)
    .then(readSwitches)
    .then(() => paintContext(tab, context, enabledFor(context)));
});

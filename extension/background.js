importScripts('verdict.js', 'pairing.js');

const API = 'http://127.0.0.1:8000/api';
const BADGE = {
  good: '#9ee85d',
  watch: '#e2ac58',
  high: '#ed6a67',
  none: '#6b716c',
};
const PLATFORMS = ['chess.com', 'lichess'];
const NAME = /^[A-Za-z0-9_-]{2,50}$/;
const POLL = 1500;
const DEADLINE = 180000;
const FRESH = 3600000;

const shown = new Map();
const following = new Set();

const slot = (tab) => `tab:${tab}`;
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function fetchJSON(path, options) {
  let response;
  try {
    response = await fetch(API + path, options);
  } catch {
    throw new Error('Start the local FoulPlay.ai service.');
  }
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      typeof data.detail === 'string'
        ? data.detail
        : 'Local service request failed.',
    );
  return data;
}

function paint(tab, entry) {
  const { tone, word } = FairplayVerdict;
  const ready = entry.status === 'ready';
  const text =
    entry.status === 'pending'
      ? '…'
      : ready && entry.score !== null
        ? String(entry.score)
        : '–';
  const title =
    entry.status === 'pending'
      ? `Reading ${entry.username}`
      : ready
        ? `${entry.username} · ${word(entry.score, entry.state)}`
        : entry.message || 'Not read';
  const toned = ready && entry.score !== null;
  const quiet = () => {};
  chrome.action.setBadgeText({ tabId: tab, text }).catch(quiet);
  chrome.action
    .setBadgeBackgroundColor({
      tabId: tab,
      color: toned ? BADGE[tone(entry.score)] : BADGE.none,
    })
    .catch(quiet);
  chrome.action
    .setBadgeTextColor({ tabId: tab, color: toned ? '#0f151d' : '#e8eef6' })
    .catch(quiet);
  chrome.action.setTitle({ tabId: tab, title }).catch(quiet);
}

function show(tab, entry) {
  shown.set(tab, entry);
  chrome.storage.session.set({ [slot(tab)]: entry }).catch(() => {});
  paint(tab, entry);
}

function settle(tab, key, fields) {
  const entry = shown.get(tab);
  if (entry?.key !== key) return false;
  show(tab, { ...entry, ...fields });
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
    settle(
      tab,
      key,
      job.status === 'pending'
        ? { job_id: job.job_id }
        : FairplayVerdict.summarize(job),
    );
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
      body: JSON.stringify({
        username: entry.username,
        platform: entry.platform,
      }),
    });
    if (settle(tab, entry.key, { job_id: job.job_id }))
      await follow(tab, entry.key, job);
  } catch (error) {
    settle(tab, entry.key, { status: 'error', message: error.message });
  }
}

async function resume(tab) {
  const entry = await restore(tab);
  if (!entry) return;
  paint(tab, entry);
  if (
    entry.status === 'error' ||
    (entry.status === 'pending' && !entry.job_id)
  ) {
    const retry = {
      key: entry.key,
      platform: entry.platform,
      username: entry.username,
      status: 'pending',
      at: Date.now(),
    };
    show(tab, retry);
    return submit(tab, retry);
  }
  if (entry.status === 'pending')
    return follow(tab, entry.key, { job_id: entry.job_id, status: 'pending' });
}

async function assess(tab, pairing) {
  const { auto = true } = await chrome.storage.local.get('auto');
  if (!auto) return;
  const key = FairplayPairing.pairingKey(pairing);
  const current = await restore(tab);
  if (
    current?.key === key &&
    !(current.status === 'ready' && Date.now() - current.at > FRESH)
  )
    return resume(tab);
  const entry = {
    key,
    platform: pairing.platform,
    username: pairing.username,
    status: 'pending',
    at: Date.now(),
  };
  show(tab, entry);
  await submit(tab, entry);
}

chrome.runtime.onMessage.addListener((message, sender) => {
  const tab = sender.tab?.id;
  if (
    message?.type === 'pairing' &&
    tab !== undefined &&
    PLATFORMS.includes(message.platform) &&
    NAME.test(message.username || '')
  ) {
    void assess(tab, {
      platform: message.platform,
      username: message.username,
    });
  } else if (
    message?.type === 'resume' &&
    !sender.tab &&
    Number.isInteger(message.tab)
  ) {
    void resume(message.tab);
  }
});

chrome.runtime.onInstalled.addListener(async ({ reason }) => {
  if (reason !== 'install' && reason !== 'update') return;
  const tabs = await chrome.tabs.query({
    url: chrome.runtime.getManifest().content_scripts[0].matches,
  });
  for (const tab of tabs)
    chrome.scripting
      .executeScript({
        target: { tabId: tab.id },
        files: ['pairing.js', 'content.js'],
      })
      .catch(() => {});
});

chrome.tabs.onRemoved.addListener((tab) => {
  shown.delete(tab);
  chrome.storage.session.remove(slot(tab)).catch(() => {});
});

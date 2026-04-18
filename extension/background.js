importScripts('verdict.js', 'pairing.js');

const API = 'http://127.0.0.1:8000/api';
const BADGE = {
  good: '#9ee85d',
  watch: '#e2ac58',
  high: '#ed6a67',
  none: '#6b716c',
};
const PLATFORMS = ['chess.com', 'lichess'];

const shown = new Map();

const slot = (tab) => `tab:${tab}`;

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

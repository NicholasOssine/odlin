(() => {
  const { read, decide, pairingKey } = globalThis.FairplayPairing;
  const remembered = `self:${location.hostname.replace(/^www\./, '')}`;
  let memory = { self: null, armed: null };
  let previous = '';
  let sent = '';
  let timer = 0;
  const watcher = Symbol('fairplay');
  globalThis.fairplayWatcher = watcher;

  function check() {
    if (!chrome.runtime?.id || globalThis.fairplayWatcher !== watcher)
      return clearInterval(timer);
    const next = decide(read(document, location.href), memory);
    if (next.self !== memory.self)
      chrome.storage.local.set({ [remembered]: next.self }).catch(() => {});
    memory = { self: next.self, armed: next.armed };
    const key = next.pairing ? pairingKey(next.pairing) : '';
    if (key && key === previous && key !== sent) {
      sent = key;
      chrome.runtime
        .sendMessage({ type: 'pairing', ...next.pairing })
        .catch(() => {});
    }
    previous = key;
  }

  chrome.storage.local.get(remembered).then((values) => {
    memory.self = values[remembered] || null;
    timer = setInterval(check, 700);
    check();
  });
})();

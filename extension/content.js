(() => {
  const { read, decide, pairingKey } = globalThis.OdlinPairing;
  const site = location.hostname.replace(/^www\./, '');
  const remembered = `self:${site}`;
  const settings = { auto: true, autoProfiles: true };
  let memory = { self: null, armed: null };
  let previousPairing = '';
  let sentPairing = '';
  let sentContext = '';
  let timer = 0;
  let rival = null;
  let path = '';
  const watcher = Symbol('odlin');
  globalThis.odlinWatcher = watcher;

  const control = globalThis.OdlinControl.createControl({
    onAnalyze: (player, inGame) =>
      chrome.runtime.sendMessage(inGame ? { type: 'pairing', ...player } : { type: 'analyzeProfile', player }),
  });

  const safeImage = (value) => {
    if (!value) return null;
    try {
      const url = new URL(value, location.href);
      return url.protocol === 'https:' ? url.href : null;
    } catch { return null; }
  };

  function profileFromPage() {
    let match;
    if (site === 'chess.com') match = /^\/member\/([A-Za-z0-9_-]{2,50})(?:\/|$)/i.exec(location.pathname);
    if (site === 'lichess.org') match = /^\/@\/([A-Za-z0-9_-]{2,50})(?:\/|$)/i.exec(location.pathname);
    if (!match) return null;
    const root = document.querySelector('main, .box, body');
    const avatar = safeImage(root?.querySelector('img[src*="avatar"], img[src*="chesscomfiles.com/uploads"], .user-show__avatar img, .profile-avatar img')?.src);
    const title = root?.querySelector('.utitle, [class*="user-title"], [data-test-element="user-title"]')?.textContent?.trim() || null;
    const ratingText = root?.querySelector('[data-cy="user-rating"], .rating, [class*="rating-value"], [class*="rating-number"]')?.textContent || '';
    const ratingMatch = ratingText.replace(/,/g, '').match(/\b([1-3]\d{2,3})\b/);
    return { platform: site === 'lichess.org' ? 'lichess' : 'chess.com', username: match[1], avatar, title, rating: ratingMatch ? Number(ratingMatch[1]) : null };
  }

  function contextFor(view, profile) {
    if (profile) return { kind: 'profile', platform: profile.platform, player: profile };
    return { kind: view?.board ? 'game' : 'idle', platform: view?.platform || (site === 'lichess.org' ? 'lichess' : 'chess.com') };
  }

  function sendContext(context) {
    const key = `${location.href}|${context.kind}|${context.player?.username || ''}`;
    if (key === sentContext) return;
    sentContext = key;
    control.reset();
    chrome.runtime.sendMessage({ type: 'pageContext', context: { ...context, url: location.href } }).catch(() => {});
  }

  function speedFor(pairing, seen) {
    const slot = `odlin:rapid:${pairing.username.toLowerCase()}`;
    try {
      if (site === 'chess.com' && sessionStorage.getItem(slot)) return 'rapid';
      if (seen === 'rapid' && previousPairing.startsWith(`${pairingKey(pairing)}:rapid`)) sessionStorage.setItem(slot, '1');
    } catch {}
    return seen || null;
  }

  function check() {
    if (!chrome.runtime?.id || globalThis.odlinWatcher !== watcher) return clearInterval(timer);
    const view = read(document, location.href);
    const profile = profileFromPage();
    sendContext(contextFor(view, profile));
    if (location.pathname !== path) {
      path = location.pathname;
      rival = null;
      sentPairing = '';
      previousPairing = '';
    }

    const next = decide(view, memory);
    if (next.pairing) {
      const speed = speedFor(next.pairing, view.speed);
      if (speed) next.pairing.speed = speed;
    }
    if (next.self !== memory.self) chrome.storage.local.set({ [remembered]: next.self }).catch(() => {});
    memory = { self: next.self, armed: next.armed };
    const key = next.pairing ? `${pairingKey(next.pairing)}:${next.pairing.speed || ''}` : '';
    if (settings.auto && key && key === previousPairing && key !== sentPairing) {
      sentPairing = key;
      chrome.runtime.sendMessage({ type: 'pairing', ...next.pairing }).catch(() => {});
    }
    previousPairing = key;
    if (next.pairing) rival = next.pairing;
    if (profile && settings.autoProfiles) control.mount(profile, false);
    else if (!profile && rival && view?.board && settings.auto) control.mount(rival, true);
    else control.remove();
  }

  chrome.runtime.onMessage.addListener((message) => {
    if (message?.type === 'analysisState') control.update(message.entry);
  });

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== 'local') return;
    if (changes.theme) control.setTheme(changes.theme.newValue || '');
    if (changes.auto) settings.auto = changes.auto.newValue !== false;
    if (changes.autoProfiles) settings.autoProfiles = changes.autoProfiles.newValue !== false;
    sentContext = '';
    if (changes.auto) sentPairing = '';
    check();
  });

  chrome.storage.local.get(['auto', 'autoProfiles', 'theme', remembered]).then((values) => {
    control.setTheme(values.theme || '');
    settings.auto = values.auto !== false;
    settings.autoProfiles = values.autoProfiles !== false;
    memory.self = values[remembered] || null;
    timer = setInterval(check, 700);
    check();
  });
})();

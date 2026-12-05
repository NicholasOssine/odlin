(function (root) {
  const same = (a, b) => typeof a === 'string' && typeof b === 'string' && a.toLowerCase() === b.toLowerCase();

  const text = (element) => element?.textContent?.trim() || '';
  const rating = (element) => {
    const match = text(element).replace(/,/g, '').match(/\b([1-3]\d{2,3})\b/);
    return match ? Number(match[1]) : null;
  };
  const image = (element) => element?.querySelector?.('img[src]')?.getAttribute('src') || null;

  function signedInName(doc) {
    const link = doc.querySelector?.('#sidebar-main-menu a[data-user-activity-key="profile"]');
    return /\/member\/([A-Za-z0-9_-]{2,50})\/?$/.exec(link?.getAttribute('href') || '')?.[1] || null;
  }

  const LICHESS_GAME = /^\/(?:game\/)?[A-Za-z0-9]{8}([A-Za-z0-9]{4})?(?:\/(?:white|black))?\/?$/;

  function chessComSpeed(doc) {
    const clocks = ['board-layout-player-top', 'board-layout-player-bottom']
      .map((id) => text(doc.getElementById(id)?.querySelector('[class*="clock-time"]')));
    if (clocks.some((clock) => /day/i.test(clock))) return 'rapid';
    const seconds = clocks.filter((clock) => clock.includes(':'))
      .map((clock) => clock.split(':').reduce((total, part) => total * 60 + Number(part), 0))
      .filter(Number.isFinite);
    if (!seconds.length) return null;
    return Math.max(...seconds) >= 600 ? 'rapid' : 'blitz';
  }

  function lichessSpeed(doc) {
    const setup = text(doc.querySelector?.('.game__meta__infos .setup'));
    if (!setup) return null;
    const match = /^\s*(\d*)([¼½¾]?)\+(\d+)/.exec(setup);
    if (!match) return 'rapid';
    const minutes = Number(match[1] || 0) + ({ '¼': 0.25, '½': 0.5, '¾': 0.75 }[match[2]] || 0);
    return minutes * 60 + 40 * Number(match[3]) >= 480 ? 'rapid' : 'blitz';
  }

  const CHESS_GAME = /^\/(?:game\/(?:(?:live|daily)\/)?|live\/game\/)(?:\d+|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})(?:\/|$)/i;

  function boardPath(platform, path) {
    if (platform === 'chess.com') return /^\/play\/(?:online|arena)(?:\/|$)/.test(path) || CHESS_GAME.test(path);
    return LICHESS_GAME.test(path);
  }

  function readChessCom(doc, path) {
    const lobby = /^\/play\/(?:online|arena)(?:\/|$)/.test(path);
    const board = boardPath('chess.com', path);
    const plate = (id) => {
      const box = doc.getElementById(id);
      const name = box?.querySelector('[data-test-element="user-tagline-username"]')?.textContent.trim();
      if (!name) return null;
      const empty = !box.querySelector('.cc-country-flag-component, [class*="user-rating"], .rating-score-rating, img[src*="chesscomfiles.com/uploads/"]');
      return {
        name: empty ? null : name,
        empty,
        bot: false,
        rating: rating(box.querySelector('[class*="rating"], .rating-score-rating')),
        avatar: image(box),
        title: text(box.querySelector('[class*="user-title"], [data-test-element="user-title"]')) || null,
      };
    };
    return {
      platform: 'chess.com',
      board,
      lobby,
      top: board ? plate('board-layout-player-top') : null,
      bottom: board ? plate('board-layout-player-bottom') : null,
      player: false,
      self: signedInName(doc),
      speed: board ? chessComSpeed(doc) : null,
    };
  }

  function readLichess(doc, path) {
    const address = LICHESS_GAME.exec(path);
    const plate = (side) => {
      const box = doc.querySelector(`.ruser-${side}`);
      if (!box) return null;
      const link = box.querySelector('a.user-link')?.getAttribute('href') || '';
      const name = /^\/@\/([A-Za-z0-9_-]{2,30})$/.exec(link)?.[1] || null;
      return {
        name,
        empty: false,
        bot: box.querySelector('.utitle')?.textContent.trim() === 'BOT',
        rating: rating(box.querySelector('rating, .rating')),
        avatar: image(box),
        title: text(box.querySelector('.utitle')) || null,
      };
    };
    return {
      platform: 'lichess',
      board: Boolean(address),
      lobby: false,
      top: address ? plate('top') : null,
      bottom: address ? plate('bottom') : null,
      player: Boolean(address?.[1]),
      self: doc.body?.dataset.username || doc.body?.dataset.user || null,
      speed: address ? lichessSpeed(doc) : null,
    };
  }

  function read(doc, href) {
    const url = new URL(href);
    if (url.hostname === 'lichess.org') return readLichess(doc, url.pathname);
    if (url.hostname === 'www.chess.com' || url.hostname === 'chess.com') return readChessCom(doc, url.pathname);
    return null;
  }

  function decide(view, memory) {
    const known = view?.self || memory.self || null;
    if (!view?.board) return { pairing: null, self: known, armed: null };
    const { top, bottom } = view;
    if (!top || !bottom) return { pairing: null, self: known, armed: memory.armed };
    if (top.empty || bottom.empty) {
      if (!view.lobby) return { pairing: null, self: known, armed: memory.armed };
      const seated = top.empty ? bottom : top;
      return { pairing: null, self: seated.name || known, armed: { seat: seated.name } };
    }
    let mine = same(top.name, known) ? top : same(bottom.name, known) ? bottom : null;
    if (!mine && memory.armed && (memory.armed.seat === null || same(memory.armed.seat, bottom.name))) mine = bottom;
    if (!mine && view.player) mine = bottom;
    const rival = mine === top ? bottom : mine === bottom ? top : null;
    return {
      pairing: rival?.name && !rival.bot ? Object.assign(
        { platform: view.platform, username: rival.name },
        rival.rating ? { rating: rival.rating } : {},
        rival.avatar ? { avatar: rival.avatar } : {},
        rival.title ? { title: rival.title } : {},
      ) : null,
      self: mine?.name || known,
      armed: null,
    };
  }

  const pairingKey = (pairing) => `${pairing.platform}:${pairing.username.toLowerCase()}`;

  root.OdlinPairing = { read, decide, pairingKey, boardPath };
})(globalThis);

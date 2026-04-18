(function (root) {
  const same = (a, b) =>
    typeof a === 'string' &&
    typeof b === 'string' &&
    a.toLowerCase() === b.toLowerCase();

  function readChessCom(doc, path) {
    const lobby = /^\/play\/(?:online|arena)(?:\/|$)/.test(path);
    const board = lobby || /^\/game\/(?:live\/|daily\/)?\d+/.test(path);
    const plate = (id) => {
      const box = doc.getElementById(id);
      const name = box
        ?.querySelector('[data-test-element="user-tagline-username"]')
        ?.textContent.trim();
      if (!name) return null;
      const empty = !box.querySelector(
        '.cc-country-flag-component, [class*="user-rating"], .rating-score-rating, img[src*="chesscomfiles.com/uploads/"]',
      );
      return { name: empty ? null : name, empty, bot: false };
    };
    return {
      platform: 'chess.com',
      board,
      lobby,
      top: board ? plate('board-layout-player-top') : null,
      bottom: board ? plate('board-layout-player-bottom') : null,
      player: false,
      self: null,
    };
  }

  function readLichess(doc, path) {
    const address =
      /^\/[A-Za-z0-9]{8}([A-Za-z0-9]{4})?(?:\/(?:white|black))?\/?$/.exec(path);
    const plate = (side) => {
      const box = doc.querySelector(`.ruser-${side}`);
      if (!box) return null;
      const link = box.querySelector('a.user-link')?.getAttribute('href') || '';
      const name = /^\/@\/([A-Za-z0-9_-]{2,30})$/.exec(link)?.[1] || null;
      return {
        name,
        empty: false,
        bot: box.querySelector('.utitle')?.textContent.trim() === 'BOT',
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
    };
  }

  function read(doc, href) {
    const url = new URL(href);
    if (url.hostname === 'lichess.org') return readLichess(doc, url.pathname);
    if (url.hostname === 'www.chess.com' || url.hostname === 'chess.com')
      return readChessCom(doc, url.pathname);
    return null;
  }

  function decide(view, memory) {
    const known = view?.self || memory.self || null;
    if (!view?.board) return { pairing: null, self: known, armed: null };
    const { top, bottom } = view;
    if (!top || !bottom)
      return { pairing: null, self: known, armed: memory.armed };
    if (top.empty || bottom.empty) {
      if (!view.lobby)
        return { pairing: null, self: known, armed: memory.armed };
      const seated = top.empty ? bottom : top;
      return {
        pairing: null,
        self: seated.name || known,
        armed: { seat: seated.name },
      };
    }
    let mine = same(top.name, known)
      ? top
      : same(bottom.name, known)
        ? bottom
        : null;
    if (
      !mine &&
      memory.armed &&
      (memory.armed.seat === null || same(memory.armed.seat, bottom.name))
    )
      mine = bottom;
    if (!mine && view.player) mine = bottom;
    const rival = mine === top ? bottom : mine === bottom ? top : null;
    return {
      pairing:
        rival?.name && !rival.bot
          ? { platform: view.platform, username: rival.name }
          : null,
      self: mine?.name || known,
      armed: null,
    };
  }

  const pairingKey = (pairing) =>
    `${pairing.platform}:${pairing.username.toLowerCase()}`;

  const api = { read, decide, pairingKey };
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.FairplayPairing = api;
})(globalThis);

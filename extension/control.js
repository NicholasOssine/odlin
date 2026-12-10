(function (root) {
  const { SITE_URL, tone, word, measurement } = root.OdlinVerdict;
  const STYLE = `
    :host { position: fixed; inset: auto max(16px,env(safe-area-inset-right)) max(16px,env(safe-area-inset-bottom)) auto; z-index: 1000; display: block; font: 14px/1.45 system-ui,sans-serif; color: #f4f4f4; --verdict: #f4f4f4 }
    * { box-sizing: border-box; margin: 0 }
    button,a { font: inherit }
    button:focus-visible,a:focus-visible { outline: 2px solid #fff; outline-offset: 3px }
    :host([data-game]) { inset: 12px 12px auto auto; display: flex; flex-direction: column-reverse; align-items: flex-end }
    :host([data-game]) .card { margin: 8px 0 0 }
    .good { --verdict: #3ddc84 }
    .mixed { --verdict: #ffc94d }
    .high { --verdict: #ff7a70 }
    .control,.card { border: 1px solid #333; background: #121212; color: #f4f4f4; box-shadow: 0 8px 28px #0008 }
    .control { display: flex; align-items: center; gap: 9px; margin-left: auto; padding: 0 16px; min-height: 44px; max-width: calc(100vw - 32px); border-radius: 999px; font-weight: 700; cursor: pointer }
    .control i { width: 9px; height: 9px; border-radius: 50%; background: var(--verdict) }
    .control:hover { border-color: #777 }
    .card { width: min(290px,calc(100vw - 32px)); margin-bottom: 8px; padding: 16px; border-radius: 18px }
    .head { display: flex; justify-content: space-between; align-items: flex-end; gap: 10px }
    .card strong { color: var(--verdict); font-size: 17px; line-height: 1.2 }
    .card b { font-size: 28px; line-height: 1 }
    .ruler { position: relative; height: 8px; margin: 14px 0 4px; border-radius: 4px; background: linear-gradient(to right,#00c853 0 calc(75% - 1.5px),transparent 0 calc(75% + 1.5px),#ffc400 0 calc(98% - 1.5px),transparent 0 calc(98% + 1.5px),#ff1f3d 0 100%) }
    .ruler span { position: absolute; top: -5px; width: 9px; height: 18px; border: 2px solid #121212; border-radius: 4px; background: #fff; transform: translateX(-50%) }
    .card p { margin: 8px 0 12px; color: #a3a3a3; font-size: 12px }
    .card a { display: block; padding: 9px 14px; border-radius: 999px; background: #fff; color: #0a0a0a; font-weight: 700; font-size: 13px; text-align: center; text-decoration: none }
    :host([data-theme='light']) { color: #232033; --verdict: #232033 }
    :host([data-theme='light']) .good { --verdict: #12753f }
    :host([data-theme='light']) .mixed { --verdict: #8a5a00 }
    :host([data-theme='light']) .high { --verdict: #b4302a }
    :host([data-theme='light']) .control, :host([data-theme='light']) .card { border-color: #e6e4ec; background: #fff; color: #232033; box-shadow: 0 8px 28px #0003 }
    :host([data-theme='light']) .control:hover { border-color: #aaa6ba }
    :host([data-theme='light']) button:focus-visible, :host([data-theme='light']) a:focus-visible { outline-color: #232033 }
    :host([data-theme='light']) .ruler span { border-color: #fff; background: #232033 }
    :host([data-theme='light']) .card p { color: #6b6880 }
    :host([data-theme='light']) .card a { background: #232033; color: #fff }
  `;

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
  }

  function labelFor(state, inGame) {
    if (state?.status === 'pending') return 'Odlin · Analyzing…';
    if (state?.status === 'error') return 'Odlin · Try again';
    if (state?.status !== 'ready') return 'Odlin · Analyze';
    const pool = inGame ? (state.pool === 'blitz' ? 'Blitz · ' : 'Rapid · ') : '';
    return `Odlin · ${pool}${state.score === null ? word(null, state.state) : `${state.score}/100`}`;
  }

  function cardFor(state, player) {
    const { score, state: status, pool, job_id: report } = state;
    const query = new URLSearchParams({ report, player: player.username, platform: player.platform, pool });
    const ruler = score === null ? '' : `<div class="ruler" aria-hidden="true"><span style="left:${score}%"></span></div>`;
    return `<div class="card ${tone(score)}">
      <div class="head"><strong>${escapeHtml(word(score, status))}</strong>${score === null ? '' : `<b>${score}</b>`}</div>
      ${ruler}
      <p>${escapeHtml(measurement(score, pool, status))}</p>
      <a href="${escapeHtml(`${SITE_URL}/?${query}`)}" target="_blank" rel="noreferrer">View player report</a>
    </div>`;
  }

  function buttonFor(state, inGame, expanded) {
    const ready = state?.status === 'ready';
    const attributes = [
      ready ? `aria-expanded="${expanded}"` : '',
      state?.status === 'pending' ? 'disabled' : '',
      state?.status === 'error' && state.message ? `title="${escapeHtml(state.message)}"` : '',
    ].join(' ');
    return `<button class="control ${tone(ready ? state.score : null)}" data-action="${ready ? 'toggle' : 'analyze'}" type="button" ${attributes}>
      ${ready ? '<i aria-hidden="true"></i>' : ''}${escapeHtml(labelFor(state, inGame))}
    </button>`;
  }

  function createControl({ onAnalyze }) {
    let host = null;
    let player = null;
    let inGame = false;
    let expanded = false;
    let theme = '';
    let state = null;
    let lastRender = '';

    function render() {
      if (!host) return;
      const system = root.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
      host.dataset.theme = theme || system;
      const own = state?.platform === player.platform && state.username?.toLowerCase() === player.username.toLowerCase() ? state : null;
      const card = own?.status === 'ready' && expanded ? cardFor(own, player) : '';
      const html = `<style>${STYLE}</style>${card}${buttonFor(own, inGame, expanded)}`;
      if (html === lastRender) return;
      lastRender = html;
      const focused = host.shadowRoot.activeElement?.matches('button');
      host.shadowRoot.innerHTML = html;
      if (focused) host.shadowRoot.querySelector('button')?.focus();
    }

    function onKey(event) {
      if (event.key !== 'Escape' || !expanded) return;
      event.stopPropagation();
      expanded = false;
      render();
      host.shadowRoot.querySelector('button')?.focus();
    }

    function onClick(event) {
      const action = event.target.closest?.('button')?.dataset.action;
      if (!action) return;
      expanded = action === 'analyze' || !expanded;
      if (action === 'analyze') {
        const { username, platform } = player;
        state = { status: 'pending', username, platform };
        onAnalyze(player, inGame).catch(() => update({ status: 'error', username, platform, message: 'Analysis unavailable' }));
      }
      render();
    }

    function remove() {
      host?.remove();
      host = null;
      lastRender = '';
    }

    function mount(next, game) {
      const key = `${game ? 'game:' : ''}${next.platform}:${next.username.toLowerCase()}`;
      if (host && (!host.isConnected || host.dataset.profile !== key)) remove();
      player = next;
      inGame = game;
      if (!host) {
        host = document.createElement('div');
        host.id = 'odlin-profile-control';
        host.dataset.profile = key;
        if (game) host.dataset.game = '';
        document.body.append(host);
        host.attachShadow({ mode: 'open' });
        host.shadowRoot.addEventListener('keydown', onKey);
        host.shadowRoot.addEventListener('click', onClick);
      }
      render();
    }

    function update(next) {
      state = next;
      render();
    }

    function setTheme(next) {
      theme = next;
      render();
    }

    function reset() {
      state = null;
      expanded = false;
    }

    return { mount, remove, update, setTheme, reset };
  }

  root.OdlinControl = { createControl };
})(globalThis);

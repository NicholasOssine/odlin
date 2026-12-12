(() => {
  const lichess = location.hostname === 'lichess.org';

  const waitFor = async (find) => {
    for (let tries = 0; tries < 50; tries += 1) {
      const found = find();
      if (found) return found;
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
    return null;
  };

  async function fillReport() {
    let text = '';
    try { text = decodeURIComponent(/^#odlin=(.*)$/.exec(location.hash)?.[1] || ''); } catch { return; }
    if (!text.startsWith('Odlin, ') || text.length > 1500) return;
    const onForm = lichess ? location.pathname === '/report' : /^\/member\/[^/]+\/?$/.test(location.pathname);
    if (!onForm) return;
    history.replaceState(history.state, '', location.pathname + location.search);

    if (lichess) {
      const box = await waitFor(() => document.querySelector('textarea[name="text"]'));
      if (!box || box.value) return;
      const reason = document.querySelector('select[name="reason"]');
      if (reason) {
        reason.value = 'cheat';
        reason.dispatchEvent(new Event('change', { bubbles: true }));
      }
      box.value = text;
      box.dispatchEvent(new Event('input', { bubbles: true }));
      return;
    }

    const menuItem = () => [...document.querySelectorAll('button, a, [role="menuitem"]')]
      .find((element) => element.textContent.trim() === 'Report' && !element.closest('.cc-modal-component'));
    let presses = 0;
    const report = await waitFor(() => {
      const item = menuItem();
      if (!item && presses++ % 5 === 0) document.querySelector('button[aria-label="More Actions"]')?.click();
      return item;
    });
    if (!report) return;
    report.click();
    const cheating = await waitFor(() => document.querySelector('input[name="reportReason"]#reason-2'));
    cheating?.click();
  }
  fillReport().catch(() => {});
})();

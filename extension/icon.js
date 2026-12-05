const MARK = [
  ['#eef0f3', 'M17 20Q24.5 12 32 12L32 28Q24.5 28 17 20Z'],
  ['#ff4438', 'M32 14C28.69 14 26 16.69 26 20C26 23.31 28.69 26 32 26Z'],
  ['#0b0d10', 'M32 17.6C30.67 17.6 29.6 18.67 29.6 20C29.6 21.33 30.67 22.4 32 22.4Z'],
  ['#eef0f3', 'M32 32L29 32L24 47L32 47Z'],
  ['#eef0f3', 'M32 47L21 47Q19 47 19 49L19 51Q19 53 21 53L32 53Z'],
  ['#eef0f3', 'M33 13h8v6h-8z'],
  ['#ff4438', 'M33 21h6v6h-6z'],
  ['#eef0f3', 'M43 17h6v6h-6z'],
  ['#eef0f3', 'M33 32h6v7h-6z'],
  ['#eef0f3', 'M33 41h8v5h-8z'],
  ['#eef0f3', 'M33 47h11v6h-11z'],
  ['#ff4438', 'M47 47h5v6h-5z'],
];

function paintIcon(tab, state) {
  if (!chrome.action.setIcon || typeof OffscreenCanvas === 'undefined' || typeof Path2D === 'undefined') return;
  const off = state === 'unsupported';
  const imageData = {};
  for (const size of [16, 32]) {
    const canvas = new OffscreenCanvas(size, size);
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, size, size);
    ctx.scale(size / 64, size / 64);
    ctx.globalAlpha = off ? 0.55 : 1;
    ctx.fillStyle = '#0b0d10';
    ctx.fill(new Path2D('M14 0H50Q64 0 64 14V50Q64 64 50 64H14Q0 64 0 50V14Q0 0 14 0Z'));
    ctx.translate(-14.26, -11.58);
    ctx.scale(1.341, 1.341);
    for (const [color, path] of MARK) {
      ctx.fillStyle = off && color === '#ff4438' ? '#7d8694' : color;
      ctx.fill(new Path2D(path));
    }
    imageData[size] = ctx.getImageData(0, 0, size, size);
  }
  chrome.action.setIcon({ tabId: tab, imageData }).catch(() => {});
}

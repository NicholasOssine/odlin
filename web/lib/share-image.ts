import { MIXED_THRESHOLD, UNUSUAL_THRESHOLD } from './format';
import { outcome, type Report } from './report';

export function makeShareImage(report: Report, pool: string): Promise<Blob | null> {
  const canvas = document.createElement('canvas');
  canvas.width = 1200;
  canvas.height = 630;
  const context = canvas.getContext('2d');
  if (!context) return Promise.resolve(null);
  const lead = report.pools[pool];
  const score = lead.scoring.score;
  const accent =
    score === null
      ? '#93a4b9'
      : score >= UNUSUAL_THRESHOLD
        ? '#e56464'
        : score >= MIXED_THRESHOLD ? '#e0a83a' : '#3fb98a';
  context.fillStyle = '#0b0c0e';
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.fillStyle = '#1c2735';
  context.fillRect(54, 54, 1092, 522);
  context.fillStyle = '#93a4b9';
  context.font = '28px Segoe UI, sans-serif';
  context.fillText('ODLIN', 96, 112);
  context.fillStyle = '#e8eef6';
  context.font = '600 46px Segoe UI, sans-serif';
  context.fillText(report.username, 96, 184);
  context.fillStyle = accent;
  context.font = '700 156px Segoe UI, sans-serif';
  context.fillText(score === null ? '—' : String(Math.floor(score)), 88, 370);
  context.font = '600 34px Segoe UI, sans-serif';
  context.fillText(outcome(lead), 100, 424);
  context.fillStyle = '#93a4b9';
  context.font = '25px Segoe UI, sans-serif';
  context.fillText(
    `${report.platform} · ${pool} · peer percentile`,
    100,
    478,
  );
  Object.entries(report.pools).forEach(([name, { scoring }], index) => {
    const x = 700 + index * 205;
    context.fillStyle = '#161f2a';
    context.fillRect(x, 190, 178, 172);
    context.fillStyle = '#93a4b9';
    context.font = '24px Segoe UI, sans-serif';
    context.fillText(name.toUpperCase(), x + 22, 230);
    context.fillStyle = '#e8eef6';
    context.font = '600 66px Segoe UI, sans-serif';
    context.fillText(
      scoring.score === null ? '—' : String(Math.floor(scoring.score)),
      x + 20,
      316,
    );
  });
  context.fillStyle = '#5f7189';
  context.font = '22px Segoe UI, sans-serif';
  context.fillText('Independent chess fair-play risk intelligence', 96, 538);
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
}

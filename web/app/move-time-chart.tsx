'use client';

import { useState } from 'react';
import type { TimeBin } from '../lib/report';

export function MoveTimeChart({ bins }: { bins: TimeBin[] }) {
  const [at, setAt] = useState<number | null>(null);
  const total = bins.reduce((sum, bin) => sum + bin.count, 0);
  const peak = Math.max(...bins.map((bin) => bin.count));
  const share = (count: number) => Math.round((100 * count) / total);
  const shown = at === null ? null : bins[at];
  return (
    <figure className="evidence-chart">
      <figcaption>
        <h3>Time spent per move</h3>
        <span>
          {shown
            ? `${share(shown.count)}% of moves took ${shown.label}`
            : `${total.toLocaleString()} moves`}
        </span>
      </figcaption>
      <div className="time-bars" aria-hidden="true" onPointerLeave={() => setAt(null)}>
        {bins.map((bin, index) => (
          <div key={bin.label} onPointerEnter={() => setAt(index)}>
            <i style={{ height: `${(100 * bin.count) / peak}%` }} />
            <span>{bin.label.replace(/s$/, '')}</span>
          </div>
        ))}
      </div>
      <div className="evidence-ends" aria-hidden="true"><span>Seconds per move</span></div>
      <table className="sr-only">
        <caption>Share of moves by time spent</caption>
        <tbody>
          {bins.map((bin) => (
            <tr key={bin.label}><th>{bin.label}</th><td>{share(bin.count)}%</td></tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}

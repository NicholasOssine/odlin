import type { CSSProperties } from 'react';
import type { Distribution } from '../lib/report';

export function ScoreRuler({ score }: { score: number }) {
  return (
    <figure className="score-figure" aria-label={`Model percentile ${Math.floor(score)} out of 100`}>
      <div className="score-ruler" style={{ '--score-position': `${score}%` } as CSSProperties}>
        <span className="score-marker" />
      </div>
      <figcaption><span>0</span><span>Model percentile</span><span>100</span></figcaption>
    </figure>
  );
}

export function ScoreDistribution({ data }: { data: Distribution }) {
  const peak = Math.max(...data.counts);
  const span = data.max - data.min;
  if (peak <= 0 || span <= 0) return null;
  const position = Math.max(0, Math.min(100, 100 * (data.margin - data.min) / span));
  return (
    <details className="score-distribution">
      <summary>See how this score compares</summary>
      <figure aria-label="Model results for similarly rated players, with a marker for this player">
        <div className="spread" aria-hidden="true">
          {data.counts.map((count, index) => <i key={index} style={{ height: `${100 * count / peak}%` }} />)}
          <b style={{ left: `${position}%` }} />
        </div>
        <figcaption><span>Players of similar rating</span><span>This player</span></figcaption>
      </figure>
    </details>
  );
}

import { CircleDot, ShieldCheck } from 'lucide-react';
import { resultTone, word } from '../lib/format';
import type { Reason } from '../lib/report';
import { Evidence } from './evidence';
import { PeerPanel } from './peer-panel';
import { ScoreRuler } from './score';

const SCORE = 84;
const RATINGS = [
  1412, 1420, 1411, 1419, 1428, 1437, 1429, 1438, 1447, 1455, 1446, 1456, 1465, 1473, 1464, 1472, 1481,
  1490, 1482, 1491, 1500, 1492, 1503, 1512, 1521, 1513, 1522, 1531, 1540, 1532, 1541, 1549, 1558, 1550,
  1561, 1570, 1578, 1571, 1580, 1589, 1581, 1592, 1600, 1608, 1599, 1609, 1618, 1626, 1619, 1628,
];
const GAMES = RATINGS.map((rating, index) => ({
  date: `2026-09-${String(1 + Math.floor(index / 2)).padStart(2, '0')}`,
  rating,
}));
const BINS = [
  { label: '0–1s', count: 96 },
  { label: '1–2s', count: 164 },
  { label: '2–4s', count: 338 },
  { label: '4–8s', count: 471 },
  { label: '8–16s', count: 322 },
  { label: '16–32s', count: 141 },
  { label: '32–64s', count: 52 },
  { label: '64s+', count: 9 },
];
const REASONS: Reason[] = [
  { feature: 'win_rate', value: 0.66, direction: 'raises', peer_percentile: 93 },
  { feature: 'account_age_log', value: Math.log1p(140), direction: 'raises', peer_percentile: 11 },
  { feature: 'rating_reversal_rate', value: 0.52, direction: 'lowers', peer_percentile: 48 },
];

export function ExampleReport() {
  return (
    <section className="example-section" aria-labelledby="example-title">
      <div className="section-heading">
        <span className="eyebrow">EXAMPLE ANALYSIS</span>
        <h2 id="example-title">A signal, not a sentence.</h2>
        <p>See where an account sits among comparable players, then inspect the patterns that moved it there.</p>
      </div>
      <article className="example-report">
        <header>
          <div className="example-avatar">Q</div>
          <div>
            <span>FICTIONAL ACCOUNT</span>
            <h3>quietbishop_47</h3>
            <p>Chess.com · Rapid</p>
          </div>
          <small><i /> EXAMPLE REPORT</small>
        </header>
        <div className="player-report example-body" data-tone={resultTone(SCORE)}>
          <div className="player-result">
            <div className="player-result-heading">
              <div>
                <p className="player-outcome">{word(SCORE, 'experimental')}</p>
                <p className="coverage-line">Based on {GAMES.length} Rapid games. Example data.</p>
              </div>
              <p className="player-score"><strong>{SCORE}</strong><span>/ 100</span></p>
            </div>
            <ScoreRuler score={SCORE} />
          </div>
          <div className="example-evidence">
            <Evidence games={GAMES} bins={BINS} />
            <PeerPanel reasons={REASONS} />
          </div>
        </div>
        <footer>
          <span><CircleDot size={14} /> Peer-calibrated</span>
          <span><ShieldCheck size={14} /> Responsible interpretation</span>
          <span>50 recent eligible games</span>
        </footer>
      </article>
    </section>
  );
}

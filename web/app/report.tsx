'use client';

import { Bookmark, Share2 } from 'lucide-react';
import { useState } from 'react';
import { day, poolName, resultTone } from '../lib/format';
import { outcome, type PoolReport, type Report } from '../lib/report';
import { Evidence } from './evidence';
import { PeerPanel } from './peer-panel';
import { ReportIdentity } from './report-identity';
import { ReportToSite } from './report-to-site';
import { ScoreDistribution, ScoreRuler } from './score';
import { ShareDialog } from './share-dialog';
import { TooFewGames } from './too-few-games';

function Result({ details, pool, score }: { details: PoolReport; pool: string; score: number }) {
  const history = details.rating_history;
  const distribution = details.scoring.reference_distribution;
  return (
    <>
      <div className="player-result-heading">
        <div>
          <h2 className="player-outcome">{outcome(details)}</h2>
          <p>{resultTone(score) === 'mixed' ? 'Some patterns differ from similar players.' : 'Compared with players of similar rating.'}</p>
        </div>
        <p className="player-score"><strong>{Math.floor(score)}</strong><span>/ 100</span></p>
      </div>
      <p className="coverage-line">
        Based on {details.coverage.games} {poolName(pool)} games
        {history.length > 1 && `, ${day(history[0].date)} – ${day(history[history.length - 1].date)}`}
      </p>
      <ScoreRuler score={score} />
      {distribution && <ScoreDistribution data={distribution} />}
    </>
  );
}

export function PlayerReport({
  report,
  onSave,
  isSaved,
  initialPool,
}: {
  report: Report;
  onSave: (report: Report) => void;
  isSaved: boolean;
  initialPool?: string;
}) {
  const [sharing, setSharing] = useState(false);
  const [pool, setPool] = useState(initialPool && report.pools[initialPool] ? initialPool : report.pool);
  const pools = Object.keys(report.pools);
  const details = report.pools[pool];
  const { score, state } = details.scoring;
  const { games, eligible_clock_moves: moves } = details.coverage;
  return (
    <section className="player-report" data-tone={resultTone(score)}>
      <ReportIdentity report={report} />
      {report.source_status === 'closed:fair_play_violations' && (
        <p className="official-closure">
          {report.platform} marks this account as closed for fair-play violations.
        </p>
      )}
      <fieldset className="report-pool-switch">
        <legend className="sr-only">Time control</legend>
        {pools.map((name) => (
          <label key={name}>
            <input type="radio" name="report-pool" checked={pool === name} onChange={() => setPool(name)} />
            <span>{poolName(name)}</span>
          </label>
        ))}
      </fieldset>
      <div className="player-result" aria-live="polite">
        {score !== null ? (
          <Result details={details} pool={pool} score={score} />
        ) : state === 'insufficient_data' ? (
          <TooFewGames
            pool={pool}
            games={games}
            moves={moves}
            other={pools.find((name) => name !== pool && report.pools[name].scoring.score !== null)}
            onSwitch={setPool}
          />
        ) : (
          <h2 className="player-outcome">{outcome(details)}</h2>
        )}
      </div>
      {report.rating_gap && (
        <p className="rating-gap">
          <strong>Rapid {report.rating_gap.rapid} · Blitz {report.rating_gap.blitz}</strong>{' '}
          Much stronger at slower chess, over {report.rating_gap.rapid_games} rapid and {report.rating_gap.blitz_games} blitz games. Many honest players are too.
        </p>
      )}
      <PeerPanel reasons={details.reasons} />
      {state !== 'insufficient_data' && <Evidence key={pool} games={details.rating_history} bins={details.histogram} />}
      <div className="account-tools">
        <button type="button" className="act" onClick={() => onSave(report)}>
          <Bookmark size={15} /> {isSaved ? 'Saved' : 'Save'}
        </button>
        <button type="button" className="act primary" onClick={() => setSharing(true)}>
          <Share2 size={15} /> Share
        </button>
        {score !== null && <ReportToSite key={pool} report={report} pool={pool} />}
      </div>
      {sharing && <ShareDialog report={report} pool={pool} close={() => setSharing(false)} />}
    </section>
  );
}

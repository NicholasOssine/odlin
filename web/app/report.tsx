'use client';

import { type CSSProperties, useState } from 'react';
import {
  ArrowDownToLine,
  Ban,
  Bookmark,
  Check,
  ChevronDown,
  Copy,
  ExternalLink,
  Flag,
} from 'lucide-react';

export type Game = {
  id: string;
  date: string;
  rating: number;
  opponent_rating: number;
  opponent: string;
  score: number;
  expected_score: number;
  time_control: string;
  median_seconds: number | null;
  eligible_clock_moves: number;
  url: string;
};
export type Report = {
  username: string;
  pool: string;
  title?: string;
  report_id?: string;
  source_status: string;
  source_observed_at: number;
  status_observed_at: number;
  feature_cutoff_at: number;
  generated_at: number;
  feature_version: string;
  scoring: {
    score: number | null;
    score_interval_95?: number[];
    state: string;
    model_version: string | null;
    reference_count: number;
    rating_band?: number[];
    reference_distribution?: {
      counts: number[];
      min: number;
      max: number;
      mean: number;
      std: number;
      margin: number;
      z: number | null;
    };
  };
  coverage: {
    games: number;
    clock_games: number;
    eligible_clock_moves: number;
    clock_fraction: number;
    excluded_games: number;
  };
  pools?: {
    pool: string;
    selected: boolean;
    score: number | null;
    games: number;
  }[];
  reasons?: { feature: string; label: string; weight: number; group: string }[];
  standout_game?: {
    id: string;
    url: string;
    date: string;
    opponent: string;
    rating: number;
    opponent_rating: number;
    score: number;
    time_control: string;
    median_seconds: number | null;
    moves: number;
    deviation: number;
    tags: string[];
  } | null;
  evidence: {
    key: string;
    title: string;
    value: number | null;
    unit: string;
  }[];
  games: Game[];
  limitations: string[];
};

const WITHOUT_SCORE: Record<string, string> = {
  model_not_trained: 'No model yet',
  insufficient_data: 'Not enough games',
  insufficient_reference: 'No peer group',
  unsupported_pool: 'No model yet',
  research_cohort_account: 'Held out for research',
};

function num(value: number | null | undefined, digits = 1) {
  return value === null || value === undefined
    ? '—'
    : value.toLocaleString(undefined, { maximumFractionDigits: digits });
}
function day(value: number | string) {
  const at =
    typeof value === 'string' ? new Date(value) : new Date(value * 1000);
  return at.toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}
function chessURL(value: string) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' &&
      ['www.chess.com', 'chess.com'].includes(url.hostname)
      ? value
      : undefined;
  } catch {
    return undefined;
  }
}

function Hundred({ score }: { score: number }) {
  const here = Math.min(100, Math.max(1, Math.ceil(score)));
  return (
    <div
      className="hundred"
      role="img"
      aria-label={`Ranks above ${Math.floor(score)} of every 100 unmarked accounts`}
    >
      {Array.from({ length: 100 }, (_, index) => {
        const cell = 100 - index;
        return (
          <i
            key={cell}
            className={cell === here ? 'here' : cell < here ? 'below' : ''}
          />
        );
      })}
    </div>
  );
}

function Spread({
  data,
}: {
  data: NonNullable<Report['scoring']['reference_distribution']>;
}) {
  const peak = Math.max(1, ...data.counts);
  const span = data.max - data.min;
  const at =
    span > 0
      ? Math.min(100, Math.max(0, ((data.margin - data.min) / span) * 100))
      : 50;
  return (
    <>
      <div
        className="spread"
        role="img"
        aria-label={`Reference accounts by model response; this account sits ${num(data.z, 1)} standard deviations from their mean`}
      >
        {data.counts.map((count, index) => (
          <i key={index} style={{ height: `${(count / peak) * 100}%` }} />
        ))}
        <b style={{ left: `${at}%` }} />
      </div>
      <p className="spread-foot">
        <span>Unmarked accounts, same rating</span>
        <b>
          {data.z !== null && data.z > 0 ? '+' : ''}
          {num(data.z, 1)}σ
        </b>
      </p>
    </>
  );
}

function summary(report: Report) {
  const game = report.standout_game;
  const rank = report.scoring.score;
  return [
    `${report.username}: rank ${rank === null ? 'none' : Math.round(rank)} of 100 against unmarked accounts of similar rating (Fairplay Lab, ${report.pool}).`,
    (report.reasons || []).length
      ? `Flagged for: ${(report.reasons || []).map((r) => r.label.toLowerCase()).join('; ')}.`
      : '',
    game
      ? `Most unusual game vs ${game.opponent} (${game.opponent_rating}) on ${day(game.date)}, ${game.moves} timed moves, median ${num(game.median_seconds)}s${game.tags.length ? `: ${game.tags.join('; ').toLowerCase()}` : ''}.`
      : '',
    game ? chessURL(game.url) || '' : '',
  ]
    .filter(Boolean)
    .join('\n');
}

function toClipboard(text: string, done: (ok: boolean) => void) {
  navigator.clipboard
    ?.writeText(text)
    .then(() => done(true))
    .catch(() => done(false));
}

function Standout({
  game,
  report,
}: {
  game: NonNullable<Report['standout_game']>;
  report: Report;
}) {
  const [copied, setCopied] = useState(false);
  const link = chessURL(game.url);
  const copy = () => {
    toClipboard(summary(report), (ok) => {
      if (!ok) return;
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    });
  };
  return (
    <div className="game">
      <div className="game-main">
        <b>
          vs {game.opponent} ({game.opponent_rating})
        </b>
        <p>
          {day(game.date)}, {game.time_control}, {game.moves} timed moves
        </p>
        {game.tags.length > 0 && (
          <div className="tags">
            {game.tags.map((tag) => (
              <span key={tag}>{tag}</span>
            ))}
          </div>
        )}
      </div>
      <div className="game-acts">
        <button
          type="button"
          className="icon"
          onClick={copy}
          aria-label="Copy for a report"
        >
          {copied ? <Check size={16} /> : <Copy size={16} />}
        </button>
        {link && (
          <a
            className="icon"
            href={link}
            target="_blank"
            rel="noreferrer"
            aria-label="Open the game on Chess.com"
          >
            <ExternalLink size={16} />
          </a>
        )}
      </div>
    </div>
  );
}

function Actions({ report }: { report: Report }) {
  const [copied, setCopied] = useState(false);
  const profile = `https://www.chess.com/member/${encodeURIComponent(report.username)}`;
  const openProfile = () =>
    window.open(profile, '_blank', 'noopener,noreferrer');
  return (
    <>
      <div className="actions">
        <button
          type="button"
          className="act flag"
          onClick={() => {
            toClipboard(summary(report), (ok) => {
              if (!ok) return;
              setCopied(true);
              setTimeout(() => setCopied(false), 1600);
            });
            openProfile();
          }}
        >
          {copied ? <Check size={15} /> : <Flag size={15} />} Report
        </button>
        <button type="button" className="act" onClick={openProfile}>
          <Ban size={15} /> Block
        </button>
      </div>
      <p className="act-note">
        Both open their profile, where Chess.com keeps Report and Block. Report
        copies the evidence above for the form.
      </p>
    </>
  );
}

export function PlayerReport({
  report,
  onSave,
  isSaved,
}: {
  report: Report;
  onSave: (r: Report) => void;
  isSaved: boolean;
}) {
  const s = report.scoring,
    c = report.coverage,
    score = s.score;
  const tone =
    score === null
      ? 'var(--faint)'
      : score >= 95
        ? 'var(--high)'
        : score >= 75
          ? 'var(--watch)'
          : 'var(--good)';
  const word =
    score === null
      ? WITHOUT_SCORE[s.state] || 'No rank'
      : score >= 95
        ? 'Highly unusual'
        : score >= 75
          ? 'Unusual'
          : 'Typical';
  const interval = s.score_interval_95;
  const certain =
    s.state === 'experimental' &&
    score !== null &&
    score >= 95 &&
    (!interval || interval[0] >= 95);
  const moveTime = report.evidence.find((e) => e.key === 'median_seconds');
  const download = () => {
    const blob = new Blob([JSON.stringify(report, null, 2)], {
      type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `fairplay-${report.username}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return (
    <section style={{ '--verdict': tone } as CSSProperties}>
      <p className="who">
        <b>{report.username}</b>
        {report.title && <i>{report.title}</i>}
        <i>to {day(report.feature_cutoff_at)}</i>
      </p>
      <div className="verdict">
        <div className="figure">
          {score === null ? (
            <p className="word alone">{word}</p>
          ) : (
            <>
              <p className="value">
                {Math.floor(score)}
                <small>of 100</small>
              </p>
              <p className="word">{word}</p>
              <p className="caveat">
                A rank against unmarked accounts, not proof of cheating.
              </p>
            </>
          )}
        </div>
        {score !== null && <Hundred score={score} />}
      </div>
      {s.reference_distribution && (
        <section className="block">
          <h2>Against similar accounts</h2>
          <Spread data={s.reference_distribution} />
        </section>
      )}
      {(report.reasons || []).length > 0 && (
        <section className="block">
          <h2>What stood out</h2>
          {report.reasons?.map((reason) => (
            <p className="reason" key={reason.feature}>
              {reason.label}
              <span>
                <i style={{ width: `${Math.max(6, reason.weight * 100)}%` }} />
              </span>
            </p>
          ))}
        </section>
      )}
      {certain && (
        <section className="block">
          {report.standout_game && (
            <>
              <h2>Most unusual game</h2>
              <Standout game={report.standout_game} report={report} />
            </>
          )}
          <Actions report={report} />
        </section>
      )}
      <section className="block numbers">
        <div>
          <b>{c.games}</b>
          <span>games</span>
        </div>
        <div>
          <b>{num(moveTime?.value)}s</b>
          <span>typical move</span>
        </div>
        <div>
          <b>{Math.round(c.clock_fraction * 100)}%</b>
          <span>clocks read</span>
        </div>
      </section>
      <details className="more">
        <summary>
          Everything else <ChevronDown size={15} />
        </summary>
        <div className="sheet">
          <div className="acts">
            <button type="button" onClick={() => onSave(report)}>
              <Bookmark size={14} /> {isSaved ? 'Saved' : 'Save'}
            </button>
            <button type="button" onClick={download}>
              <ArrowDownToLine size={14} /> Export
            </button>
          </div>
          <div>
            <h3>Reading this</h3>
            <p>
              A classifier trained on accounts publicly closed for fair-play
              violations scores this account, and that score is ranked against
              separate unmarked accounts of similar rating. Unmarked accounts
              are not verified clean, and ordinary players fill the whole 0–100
              scale, so a high rank raises a question rather than settling one.
            </p>
            <p>
              Each time control is modelled on its own. The report follows the
              history this account supports best — {report.pool}, chosen by
              games and usable clocks, never by which one scored higher.
              {report.pools
                ?.filter((p) => !p.selected && p.games > 0)
                .map(
                  (p) =>
                    ` Its ${p.pool} history holds ${p.games} games${p.score === null ? ' and no rank of its own' : `, ranked ${Math.floor(p.score)}`}.`,
                )}
            </p>
            <ul>
              {report.limitations.map((limit) => (
                <li key={limit}>{limit}</li>
              ))}
            </ul>
          </div>
          <div>
            <h3>Receipt</h3>
            <dl className="rows">
              <div>
                <dt>Account status</dt>
                <dd>{report.source_status}</dd>
              </div>
              <div>
                <dt>Status seen</dt>
                <dd>{day(report.status_observed_at)}</dd>
              </div>
              <div>
                <dt>Games before</dt>
                <dd>{day(report.feature_cutoff_at)}</dd>
              </div>
              <div>
                <dt>Oldest fetch</dt>
                <dd>{day(report.source_observed_at)}</dd>
              </div>
              <div>
                <dt>Model</dt>
                <dd>{s.model_version || 'none active'}</dd>
              </div>
              <div>
                <dt>Features</dt>
                <dd>{report.feature_version}</dd>
              </div>
              <div>
                <dt>Reference accounts</dt>
                <dd>
                  {s.reference_count || '—'}
                  {s.rating_band ? `, rated ${s.rating_band.join('–')}` : ''}
                </dd>
              </div>
              <div>
                <dt>Excluded games</dt>
                <dd>{c.excluded_games}</dd>
              </div>
            </dl>
          </div>
          <div>
            <h3>Games</h3>
            <div className="scroller">
              <table className="table">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Opponent</th>
                    <th>Rating</th>
                    <th>Control</th>
                    <th>Result</th>
                    <th>Move</th>
                    <th>
                      <span className="sr-only">Link</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {report.games.map((game) => (
                    <tr key={game.id}>
                      <td>{game.date.slice(0, 10)}</td>
                      <td>{game.opponent}</td>
                      <td>
                        {game.rating}/{game.opponent_rating}
                      </td>
                      <td>{game.time_control}</td>
                      <td
                        className={
                          game.score === 1
                            ? 'win'
                            : game.score === 0
                              ? 'loss'
                              : ''
                        }
                      >
                        {game.score === 1
                          ? 'win'
                          : game.score === 0
                            ? 'loss'
                            : 'draw'}
                      </td>
                      <td>{num(game.median_seconds)}s</td>
                      <td>
                        {chessURL(game.url) && (
                          <a
                            href={chessURL(game.url)}
                            target="_blank"
                            rel="noreferrer"
                            aria-label={`Open the game against ${game.opponent}`}
                          >
                            <ExternalLink size={13} />
                          </a>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </details>
    </section>
  );
}

'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Cpu, Link2, User } from 'lucide-react';
import {
  Bar,
  Distribution,
  Hundred,
  type Spread,
  day,
  gameURL,
  num,
  runJob,
  tone,
  word,
} from '../parts';

type MoveRow = {
  ply: number;
  seconds: number;
  branching: number | null;
  obvious: boolean;
  forced: boolean;
  recapture: boolean;
  check: boolean;
  capture: boolean;
  eligible: boolean;
};
type Engine = {
  available: boolean;
  reason?: string;
  engine?: string;
  depth?: number;
  reviewed?: number;
  match_rate?: number;
  mean_loss?: number;
  clean_share?: number;
  moves?: { ply: number; match: boolean; loss: number }[];
};
type Side = {
  colour: string;
  username: string;
  rating: number;
  opponent: string;
  opponent_rating: number;
  score: number;
  median_seconds: number | null;
  timed_moves: number;
  eligible: boolean;
  moves: MoveRow[];
  features: Record<string, number | null>;
  scoring: {
    score: number | null;
    state: string;
    model_version: string | null;
    reference_count: number;
    reference_distribution?: Spread;
    contributions: { feature: string; label?: string; contribution: number }[];
  };
  engine: Engine | null;
};
type GameReport = {
  platform: string;
  url: string;
  pool: string;
  time_control: string;
  end_time: number;
  players: Record<string, { username: string; rating: number | null }>;
  sides: Record<string, Side>;
  selected: string;
  engine_available: boolean;
  limitations: string[];
  report_id?: string;
};

function Moves({ side }: { side: Side }) {
  const matches = new Map(
    (side.engine?.moves || []).map((m) => [m.ply, m] as const),
  );
  const peak = Math.max(1, ...side.moves.map((m) => m.seconds));
  return (
    <>
      <div
        className="moves"
        role="img"
        aria-label={`Move times for ${side.username}, ${side.moves.length} moves`}
      >
        {side.moves.map((move) => {
          const engine = matches.get(move.ply);
          return (
            <div
              key={move.ply}
              className={`move${move.obvious ? ' plain' : ''}`}
              title={`Move ${Math.ceil(move.ply / 2)}: ${num(move.seconds)}s${move.obvious ? ', obvious' : ''}${engine ? (engine.match ? ', engine first choice' : `, ${engine.loss}cp behind`) : ''}`}
            >
              {engine?.match && <b />}
              <i
                style={{
                  height: `${(Math.log1p(move.seconds) / Math.log1p(peak)) * 100}%`,
                }}
              />
            </div>
          );
        })}
      </div>
      <p className="legend">
        <span>
          <i className="swatch" /> thought about
        </span>
        <span>
          <i className="swatch plain" /> obvious
        </span>
        {side.engine?.available && (
          <span>
            <b className="swatch dot" /> engine first choice
          </span>
        )}
      </p>
    </>
  );
}

export default function GamePage() {
  const [url, setUrl] = useState('');
  const [username, setUsername] = useState('');
  const [report, setReport] = useState<GameReport | null>(null);
  const [side, setSide] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const controller = useRef<AbortController | null>(null);
  const analyze = useCallback(
    async (target: string, player: string, engine: boolean) => {
      if (!target.trim()) throw new Error('Paste a game link.');
      controller.current?.abort();
      const current = new AbortController();
      controller.current = current;
      setBusy(true);
      setError('');
      try {
        const result = await runJob<GameReport>(
          '/api/games',
          { url: target.trim(), username: player.trim() || null, engine },
          current.signal,
        );
        setReport(result);
        setSide(result.selected);
        return result;
      } catch (e) {
        if (current.signal.aborted) return null;
        setError(
          e instanceof Error ? e.message : 'That game could not be read.',
        );
        throw e;
      } finally {
        if (controller.current === current) setBusy(false);
      }
    },
    [],
  );
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const target = params.get('url') || '';
    const player = params.get('username') || '';
    if (target) {
      setUrl(target);
      setUsername(player);
      void analyze(target, player, false).catch(() => {});
    }
    return () => controller.current?.abort();
  }, [analyze]);
  const chosen = report?.sides[side] || null;
  const link = report ? gameURL(report.url) : undefined;
  return (
    <main className="shell">
      <Bar here="game" />
      <div className={report || busy ? undefined : 'opening'}>
        <form
          className="find"
          onSubmit={(event) => {
            event.preventDefault();
            void analyze(url, username, false).catch(() => {});
          }}
        >
          <label className="find-input">
            <span className="sr-only">Game link</span>
            <Link2 size={17} />
            <input
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              placeholder="lichess.org or chess.com game link"
              autoComplete="off"
              required
              disabled={busy}
            />
          </label>
          {url.toLowerCase().includes('chess.com') && (
            <label className="find-user">
              <span className="sr-only">Either player&apos;s username</span>
              <User size={16} />
              <input
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                placeholder="either player"
                autoComplete="off"
                disabled={busy}
              />
            </label>
          )}
          <button type="submit" disabled={busy}>
            {busy ? 'Reading' : 'Check'}
          </button>
        </form>
        {error && <p className="notice">{error}</p>}
      </div>
      {busy && (
        <div className="waiting" aria-hidden="true">
          <i />
          <i />
          <i />
          <i />
        </div>
      )}
      {report && chosen && !busy && (
        <section
          style={
            { '--verdict': tone(chosen.scoring.score) } as React.CSSProperties
          }
        >
          <p className="who">
            <b>{report.players.white.username}</b>
            <i>vs</i>
            <b>{report.players.black.username}</b>
            <i>
              {report.time_control}, {day(report.end_time)}
            </i>
          </p>
          <nav className="sides" aria-label="Player to analyze">
            {Object.values(report.sides).map((one) => (
              <button
                key={one.colour}
                type="button"
                className={one.colour === side ? 'on' : undefined}
                onClick={() => setSide(one.colour)}
              >
                {one.username}
              </button>
            ))}
          </nav>
          <div className="verdict">
            <div className="figure">
              {chosen.scoring.score === null ? (
                <p className="word alone">{word(null, chosen.scoring.state)}</p>
              ) : (
                <>
                  <p className="value">
                    {Math.floor(chosen.scoring.score)}
                    <small>of 100</small>
                  </p>
                  <p className="word">
                    {word(chosen.scoring.score, chosen.scoring.state)}
                  </p>
                  <p className="caveat">
                    How this game&apos;s timing compares with games by unmarked
                    accounts. One game proves nothing on its own.
                  </p>
                </>
              )}
            </div>
            {chosen.scoring.score !== null && (
              <Hundred score={chosen.scoring.score} of="unmarked games" />
            )}
          </div>
          {chosen.scoring.reference_distribution && (
            <section className="block">
              <h2>Against similar games</h2>
              <Distribution
                data={chosen.scoring.reference_distribution}
                of="Games by unmarked accounts"
              />
            </section>
          )}
          <section className="block">
            <h2>Every move, and how long it took</h2>
            <Moves side={chosen} />
          </section>
          {chosen.scoring.contributions.length > 0 && (
            <section className="block">
              <h2>What stood out</h2>
              {chosen.scoring.contributions
                .filter((c) => c.contribution > 0)
                .slice(0, 3)
                .map((c) => (
                  <p className="reason" key={c.feature}>
                    {c.label || c.feature.replaceAll('_', ' ')}
                    <span>
                      <i
                        style={{
                          width: `${Math.min(100, Math.max(6, c.contribution * 120))}%`,
                        }}
                      />
                    </span>
                  </p>
                ))}
            </section>
          )}
          <section className="block">
            <h2>Engine review</h2>
            {chosen.engine?.available ? (
              <div className="numbers">
                <div>
                  <b>{Math.round((chosen.engine.match_rate || 0) * 100)}%</b>
                  <span>first choice</span>
                </div>
                <div>
                  <b>{num(chosen.engine.mean_loss, 0)}</b>
                  <span>average loss (cp)</span>
                </div>
                <div>
                  <b>{chosen.engine.reviewed}</b>
                  <span>moves reviewed</span>
                </div>
              </div>
            ) : report.engine_available ? (
              <div className="actions">
                <button
                  type="button"
                  className="act"
                  onClick={() =>
                    void analyze(url, username, true).catch(() => {})
                  }
                >
                  <Cpu size={15} /> Run engine
                </button>
              </div>
            ) : (
              <p className="act-note">
                {chosen.engine?.reason ||
                  'No engine configured. Set FAIRPLAY_STOCKFISH to a UCI engine to compare moves.'}
              </p>
            )}
          </section>
          <section className="block numbers">
            <div>
              <b>{chosen.timed_moves}</b>
              <span>timed moves</span>
            </div>
            <div>
              <b>{num(chosen.median_seconds)}s</b>
              <span>typical move</span>
            </div>
            <div>
              <b>
                {Math.round(
                  (chosen.moves.filter((m) => m.obvious).length /
                    Math.max(1, chosen.moves.length)) *
                    100,
                )}
                %
              </b>
              <span>obvious moves</span>
            </div>
          </section>
          <details className="more">
            <summary>Everything else</summary>
            <div className="sheet">
              <div>
                <h3>Reading this</h3>
                <p>
                  Games inherit their account&apos;s public status while the
                  model is trained, so a high rank means this game looks like
                  games from flagged accounts — not that this game was assisted.
                </p>
                <ul>
                  {report.limitations.map((limit) => (
                    <li key={limit}>{limit}</li>
                  ))}
                </ul>
                {link && (
                  <p>
                    <a href={link} target="_blank" rel="noreferrer">
                      Open the game on {report.platform}
                    </a>
                  </p>
                )}
              </div>
              <div>
                <h3>Moves</h3>
                <div className="scroller">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Move</th>
                        <th>Seconds</th>
                        <th>Legal moves</th>
                        <th>Marked</th>
                      </tr>
                    </thead>
                    <tbody>
                      {chosen.moves.map((move) => (
                        <tr key={move.ply}>
                          <td>{Math.ceil(move.ply / 2)}</td>
                          <td>{num(move.seconds)}</td>
                          <td>{move.branching ?? '—'}</td>
                          <td>
                            {[
                              move.forced && 'forced',
                              move.recapture && 'recapture',
                              move.check && 'in check',
                              move.obvious && 'obvious',
                            ]
                              .filter(Boolean)
                              .join(', ') || '—'}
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
      )}
      <p className="foot">
        Public games only. Chess.com games open from an account report; Lichess
        links work on their own.
      </p>
    </main>
  );
}

'use client';

import { useCallback, useRef, useState } from 'react';
import { Link2, User } from 'lucide-react';
import { Bar, Hundred, type Spread, day, gameURL, runJob, tone, word } from '../parts';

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
        </section>
      )}
      <p className="foot">
        Public games only. Chess.com games open from an account report; Lichess
        links work on their own.
      </p>
    </main>
  );
}

'use client';

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import { Search } from 'lucide-react';
import { Bar, fetchJob, runJob } from './parts';
import { PlayerReport, type Report } from './report';

type Saved = { id: string; username: string; platform?: string };
type Platform = 'chess.com' | 'lichess';

function subscribeSaved(notify: () => void) {
  window.addEventListener('storage', notify);
  window.addEventListener('fairplay-saved', notify);
  return () => {
    window.removeEventListener('storage', notify);
    window.removeEventListener('fairplay-saved', notify);
  };
}
function savedSnapshot() {
  try {
    return localStorage.getItem('fairplay-reports') || '[]';
  } catch {
    return '[]';
  }
}
function serverSnapshot() {
  return '[]';
}

function platformOf(value: string, fallback: Platform): Platform {
  const text = value.toLowerCase();
  if (text.includes('lichess.org')) return 'lichess';
  if (text.includes('chess.com')) return 'chess.com';
  return fallback;
}

export default function Home() {
  const [username, setUsername] = useState('');
  const [platform, setPlatform] = useState<Platform>('chess.com');
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const savedRaw = useSyncExternalStore(
    subscribeSaved,
    savedSnapshot,
    serverSnapshot,
  );
  const saved = useMemo<Saved[]>(() => {
    try {
      const values = JSON.parse(savedRaw);
      return Array.isArray(values)
        ? values
            .filter(
              (x: Saved) =>
                typeof x?.id === 'string' &&
                /^[a-f0-9]{32}$/.test(x.id) &&
                typeof x.username === 'string',
            )
            .map((x: Saved) => ({ id: x.id, username: x.username }))
            .slice(0, 8)
        : [];
    } catch {
      return [];
    }
  }, [savedRaw]);
  const controller = useRef<AbortController | null>(null);
  const analyze = useCallback(async (name: string, where: Platform) => {
    if (!name.trim()) throw new Error('Enter a username.');
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    setBusy(true);
    setError('');
    setReport(null);
    setUsername(name);
    setPlatform(where);
    setMessage(`Reading ${name}`);
    try {
      const result = await runJob<Report>(
        '/api/analyses',
        { username: name, platform: where },
        current.signal,
      );
      setReport(result);
      setMessage(`${name} ready`);
      return {
        username: result.username,
        platform: result.platform,
        score: result.scoring.score,
        state: result.scoring.state,
        pool: result.pool,
        report_id: result.report_id,
      };
    } catch (e) {
      if (current.signal.aborted) return null;
      setError(
        e instanceof Error ? e.message : 'The local service did not answer.',
      );
      throw e;
    } finally {
      if (controller.current === current) setBusy(false);
    }
  }, []);
  const open = useCallback((id: string) => {
    void fetchJob<Report>(`/api/analyses/${id}`)
      .then((result) => {
        setReport(result);
        setUsername(result.username);
        setError('');
      })
      .catch((e: Error) => setError(e.message));
  }, []);
  useEffect(() => {
    const id = new URLSearchParams(location.search).get('report');
    if (id && /^[a-f0-9]{32}$/.test(id)) open(id);
    return () => controller.current?.abort();
  }, [open]);
  useEffect(() => {
    const context = (
      document as Document & {
        modelContext?: {
          registerTool: (tool: object, options: object) => void | Promise<void>;
        };
      }
    ).modelContext;
    if (!context?.registerTool) return;
    const life = new AbortController();
    try {
      Promise.resolve(
        context.registerTool(
          {
            name: 'analyze_player_history',
            description:
              'Fetch completed Chess.com or Lichess history and display a local report; may return no rank if evidence or a trained model is unavailable.',
            inputSchema: {
              type: 'object',
              properties: {
                username: { type: 'string' },
                platform: { type: 'string', enum: ['chess.com', 'lichess'] },
              },
              required: ['username'],
              additionalProperties: false,
            },
            annotations: { readOnlyHint: false, untrustedContentHint: true },
            execute: async (input: unknown) => {
              const value = input as { username?: unknown; platform?: unknown };
              if (typeof value?.username !== 'string')
                throw new Error('username is required');
              const where =
                value.platform === 'lichess' ? 'lichess' : 'chess.com';
              return analyze(value.username, platformOf(value.username, where));
            },
          },
          { signal: life.signal },
        ),
      ).catch(() => {});
    } catch {}
    return () => life.abort();
  }, [analyze]);
  const save = (r: Report) => {
    if (!r.report_id) return;
    const entries = [
      { id: r.report_id, username: r.username, platform: r.platform },
      ...saved.filter((s) => s.id !== r.report_id),
    ].slice(0, 8);
    try {
      localStorage.setItem('fairplay-reports', JSON.stringify(entries));
      window.dispatchEvent(new Event('fairplay-saved'));
    } catch {
      setError('Browser storage is unavailable. Export keeps a copy instead.');
    }
  };
  const resting = !report && !busy;
  const chosen = platformOf(username, platform);
  return (
    <main className="shell">
      <Bar here="account" />
      <div className={resting ? 'opening' : undefined}>
        <form
          className="find"
          onSubmit={(event) => {
            event.preventDefault();
            void analyze(username, chosen).catch(() => {});
          }}
        >
          <label className="find-input">
            <span className="sr-only">Username</span>
            <Search size={17} />
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="Username or profile link"
              autoComplete="off"
              required
              disabled={busy}
            />
          </label>
          <fieldset className="where">
            <legend className="sr-only">Platform</legend>
            {(['chess.com', 'lichess'] as Platform[]).map((option) => (
              <button
                key={option}
                type="button"
                className={chosen === option ? 'on' : undefined}
                aria-pressed={chosen === option}
                onClick={() => setPlatform(option)}
              >
                {option}
              </button>
            ))}
          </fieldset>
          <button type="submit" disabled={busy}>
            {busy ? 'Reading' : 'Check'}
          </button>
        </form>
        {resting && saved.length > 0 && (
          <nav className="recent" aria-label="Saved accounts">
            {saved.map((entry) => (
              <button
                key={entry.id}
                type="button"
                onClick={() => open(entry.id)}
              >
                {entry.username}
              </button>
            ))}
            <button
              type="button"
              onClick={() => {
                localStorage.removeItem('fairplay-reports');
                window.dispatchEvent(new Event('fairplay-saved'));
              }}
            >
              Clear
            </button>
          </nav>
        )}
        {error && <p className="notice">{error}</p>}
      </div>
      <output className="sr-only" aria-live="polite">
        {message}
      </output>
      {busy && (
        <div className="waiting" aria-hidden="true">
          <i />
          <i />
          <i />
          <i />
        </div>
      )}
      {report && !busy && (
        <PlayerReport
          key={report.report_id}
          report={report}
          onSave={save}
          isSaved={saved.some((entry) => entry.id === report.report_id)}
        />
      )}
      <p className="foot">Public games only, from Chess.com and Lichess.</p>
    </main>
  );
}

'use client';

import { useCallback, useRef, useState, useSyncExternalStore } from 'react';
import { Moon, Search, Sun } from 'lucide-react';
import { PlayerReport, type Report } from './report';

type Job = {
  job_id: string;
  status: string;
  message?: string;
  report?: Report;
};
function delay(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Aborted', 'AbortError'));
      return;
    }
    const done = () => {
      signal.removeEventListener('abort', abort);
      resolve();
    };
    const timer = setTimeout(done, ms);
    const abort = () => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    signal.addEventListener('abort', abort, { once: true });
  });
}

async function request(path: string, options?: RequestInit): Promise<Job> {
  const response = await fetch(path, options);
  const data = (await response.json()) as Partial<Job> & { detail?: unknown };
  if (!response.ok)
    throw new Error(
      typeof data.detail === 'string'
        ? data.detail
        : 'That account could not be read. Check the name and the local service.',
    );
  if (typeof data.job_id !== 'string' || typeof data.status !== 'string')
    throw new Error('The service returned an unreadable response.');
  return data as Job;
}

function subscribeTheme(notify: () => void) {
  window.addEventListener('fairplay-theme', notify);
  return () => window.removeEventListener('fairplay-theme', notify);
}
function themeSnapshot() {
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
}
function serverTheme() {
  return 'dark' as const;
}

function Theme() {
  const theme = useSyncExternalStore(
    subscribeTheme,
    themeSnapshot,
    serverTheme,
  );
  const flip = () => {
    const next = theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem('fairplay-theme', next);
    } catch {}
    window.dispatchEvent(new Event('fairplay-theme'));
  };
  return (
    <button
      type="button"
      className="theme"
      onClick={flip}
      aria-label={theme === 'dark' ? 'Switch to light' : 'Switch to dark'}
    >
      {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
    </button>
  );
}

function Mark() {
  return (
    <span className="mark">
      <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
        <rect width="18" height="18" rx="2" fill="var(--raised)" />
        <rect x="0" y="0" width="9" height="9" fill="var(--dim)" />
        <rect x="9" y="9" width="9" height="9" fill="var(--dim)" />
      </svg>
      <b>Fairplay</b>
      <span>lab</span>
    </span>
  );
}

export default function Home() {
  const [username, setUsername] = useState('');
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const controller = useRef<AbortController | null>(null);
  const analyze = useCallback(async (name: string) => {
    if (!name.trim()) throw new Error('Enter a Chess.com username.');
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    setBusy(true);
    setError('');
    setReport(null);
    setUsername(name);
    setMessage(`Reading ${name}`);
    try {
      let job: Job = await request('/api/analyses', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: name }),
        signal: current.signal,
      });
      const deadline = Date.now() + 90000;
      while (job.status === 'pending' && Date.now() < deadline) {
        await delay(1200, current.signal);
        job = await request(`/api/analyses/${job.job_id}`, {
          signal: current.signal,
        });
      }
      if (current.signal.aborted) return null;
      if (job.status === 'error')
        throw new Error(job.message || 'That account could not be read.');
      if (!job.report)
        throw new Error('Still reading games. Search again to pick it up.');
      setReport(job.report);
      setMessage(`${name} ready`);
      return {
        username: job.report.username,
        score: job.report.scoring.score,
        state: job.report.scoring.state,
        pool: job.report.pool,
        report_id: job.job_id,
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
  const resting = !report && !busy;
  return (
    <main className="shell">
      <header className="bar">
        <Mark />
        <Theme />
      </header>
      <div className={resting ? 'opening' : undefined}>
        <form
          className="find"
          onSubmit={(event) => {
            event.preventDefault();
            void analyze(username).catch(() => {});
          }}
        >
          <label className="find-input">
            <span className="sr-only">Chess.com username</span>
            <Search size={17} />
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="Chess.com username"
              autoComplete="off"
              required
              disabled={busy}
            />
          </label>
          <button type="submit" disabled={busy}>
            {busy ? 'Reading' : 'Check'}
          </button>
        </form>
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
        />
      )}
      <p className="foot">
        Public games only.{' '}
        <a
          href="https://www.chess.com/news/view/published-data-api"
          target="_blank"
          rel="noreferrer"
        >
          Chess.com data
        </a>
      </p>
    </main>
  );
}

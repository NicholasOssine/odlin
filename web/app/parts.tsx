'use client';

import Link from 'next/link';
import { Moon, Sun } from 'lucide-react';
import { useSyncExternalStore } from 'react';

export type Spread = {
  counts: number[];
  min: number;
  max: number;
  mean: number;
  std: number;
  margin: number;
  z: number | null;
};

export const WITHOUT_SCORE: Record<string, string> = {
  model_not_trained: 'No model yet',
  insufficient_data: 'Not enough moves',
  insufficient_reference: 'No peer group',
  unsupported_pool: 'No model yet',
  unsupported_platform: 'No model yet',
  research_cohort_account: 'Held out for research',
};

export function tone(score: number | null) {
  if (score === null) return 'var(--faint)';
  return score >= 95
    ? 'var(--high)'
    : score >= 75
      ? 'var(--watch)'
      : 'var(--good)';
}
export function word(score: number | null, state: string) {
  if (score === null) return WITHOUT_SCORE[state] || 'No rank';
  return score >= 95 ? 'Highly unusual' : score >= 75 ? 'Unusual' : 'Typical';
}
export function num(value: number | null | undefined, digits = 1) {
  return value === null || value === undefined
    ? '—'
    : value.toLocaleString(undefined, { maximumFractionDigits: digits });
}
export function day(value: number | string) {
  const at =
    typeof value === 'string' ? new Date(value) : new Date(value * 1000);
  return at.toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}
export function gameURL(value: string) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' &&
      ['www.chess.com', 'chess.com', 'lichess.org'].includes(url.hostname)
      ? value
      : undefined;
  } catch {
    return undefined;
  }
}

export type Job<T> = {
  job_id: string;
  status: string;
  message?: string;
  report?: T;
};

function pause(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal.aborted)
      return reject(new DOMException('Aborted', 'AbortError'));
    const stop = () => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', stop);
      resolve();
    }, ms);
    signal.addEventListener('abort', stop, { once: true });
  });
}

async function ask<T>(path: string, options: RequestInit): Promise<Job<T>> {
  const response = await fetch(path, options);
  const data = (await response.json()) as Partial<Job<T>> & {
    detail?: unknown;
  };
  if (!response.ok)
    throw new Error(
      typeof data.detail === 'string'
        ? data.detail
        : 'The local service could not complete that request.',
    );
  if (typeof data.job_id !== 'string' || typeof data.status !== 'string')
    throw new Error('The service returned an unreadable response.');
  return data as Job<T>;
}

export async function runJob<T>(
  path: string,
  body: object,
  signal: AbortSignal,
): Promise<T> {
  let job = await ask<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  const deadline = Date.now() + 120000;
  while (job.status === 'pending' && Date.now() < deadline) {
    await pause(1200, signal);
    job = await ask<T>(`${path}/${job.job_id}`, { signal });
  }
  if (job.status === 'error')
    throw new Error(job.message || 'That could not be read.');
  if (!job.report) throw new Error('Still working. Try again in a moment.');
  return job.report;
}

export async function fetchJob<T>(path: string): Promise<T> {
  const job = await ask<T>(path, {});
  if (!job.report) throw new Error('That report is gone. Search again.');
  return job.report;
}

export function Hundred({ score, of }: { score: number; of: string }) {
  const here = Math.min(100, Math.max(1, Math.ceil(score)));
  return (
    <div
      className="hundred"
      role="img"
      aria-label={`Ranks above ${Math.floor(score)} of every 100 ${of}`}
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

export function Distribution({ data, of }: { data: Spread; of: string }) {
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
        aria-label={`Reference ${of} by model response; this one sits ${num(data.z, 1)} standard deviations from their mean`}
      >
        {data.counts.map((count, index) => (
          <i key={index} style={{ height: `${(count / peak) * 100}%` }} />
        ))}
        <b style={{ left: `${at}%` }} />
      </div>
      <p className="spread-foot">
        <span>{of}</span>
        <b>
          {data.z !== null && data.z > 0 ? '+' : ''}
          {num(data.z, 1)}σ
        </b>
      </p>
    </>
  );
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

export function Theme() {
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

export function Bar({ here }: { here: 'account' | 'game' }) {
  return (
    <header className="bar">
      <span className="mark">
        <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
          <rect width="18" height="18" rx="2" fill="var(--raised)" />
          <rect width="9" height="9" fill="var(--dim)" />
          <rect x="9" y="9" width="9" height="9" fill="var(--dim)" />
        </svg>
        <b>Fairplay</b>
      </span>
      <nav className="tabs">
        <Link href="/" aria-current={here === 'account' ? 'page' : undefined}>
          Account
        </Link>
        <Link href="/game" aria-current={here === 'game' ? 'page' : undefined}>
          Game
        </Link>
      </nav>
      <Theme />
    </header>
  );
}

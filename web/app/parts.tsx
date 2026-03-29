'use client';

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

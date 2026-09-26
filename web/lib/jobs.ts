import { apiRequest, postJSON } from './api';

type Job<T> = {
  job_id: string;
  status: string;
  message?: string;
  report?: T;
  suggestions?: string[];
};

export class JobError extends Error {
  suggestions: string[];
  constructor(job: Job<unknown>) {
    super(job.message || 'That could not be read.');
    this.suggestions = job.suggestions || [];
  }
}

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

export async function runJob<T>(path: string, body: object, signal: AbortSignal): Promise<T> {
  let job = await postJSON<Job<T>>(path, body, signal);
  const deadline = Date.now() + 120000;
  while (job.status === 'pending' && Date.now() < deadline) {
    await pause(1200, signal);
    job = await apiRequest<Job<T>>(`${path}/${job.job_id}`, { signal });
  }
  if (job.status === 'error') throw new JobError(job);
  if (!job.report) throw new Error('Still working. Try again in a moment.');
  return job.report;
}

export async function fetchJob<T>(path: string): Promise<T> {
  const job = await apiRequest<Job<T>>(path);
  if (!job.report) throw new Error('That report is gone. Search again.');
  return job.report;
}

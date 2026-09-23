export class ScanLimitError extends Error {}

export async function apiRequest<T>(path: string, options: RequestInit = {}) {
  let response: Response;
  try {
    response = await fetch(path, { ...options, credentials: 'include' });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new Error('Could not reach the Odlin service. Try again shortly.');
  }
  const data = (await response.json().catch(() => null)) as (T & { detail?: unknown }) | null;
  if (!data || typeof data !== 'object') {
    if (response.status === 502 || response.status === 503 || response.status === 504) {
      throw new Error('The Odlin service is temporarily unavailable. Try again shortly.');
    }
    throw new Error(
      `The Odlin service returned an unreadable response (HTTP ${response.status}). Try again shortly.`,
    );
  }
  if (response.status === 429 && response.headers.get('X-Scan-Limit') === 'guest') {
    window.dispatchEvent(new CustomEvent('odlin:scan-limit', { detail: { retryAfter: Number(response.headers.get('Retry-After')) || 0 } }));
    throw new ScanLimitError(typeof data.detail === 'string' ? data.detail : 'No scans left today.');
  }
  if (!response.ok)
    throw new Error(
      typeof data.detail === 'string'
        ? data.detail
        : 'That request could not be completed.',
    );
  return data;
}

export function postJSON<T>(path: string, body: object, signal?: AbortSignal) {
  return apiRequest<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
}

'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { apiRequest } from '../lib/api';
import type { ScanUsage } from './use-scan-usage';

export function ScanLimitDialog() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [usage, setUsage] = useState<ScanUsage | null>(null);
  const [resetAt, setResetAt] = useState('');
  const [next, setNext] = useState('/');
  useEffect(() => {
    const opened = (event: Event) => {
      const retryAfter = (event as CustomEvent<{ retryAfter: number }>).detail?.retryAfter || 0;
      setResetAt(retryAfter ? new Date(Date.now() + retryAfter * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : '');
      setNext(location.pathname + location.search);
      void apiRequest<ScanUsage>('/api/scan-usage').then(setUsage).catch(() => {});
      if (!dialog.current?.open) dialog.current?.showModal();
    };
    window.addEventListener('odlin:scan-limit', opened);
    return () => window.removeEventListener('odlin:scan-limit', opened);
  }, []);
  const query = `?next=${encodeURIComponent(next)}`;
  return (
    <dialog ref={dialog} className="limit-dialog" aria-labelledby="limit-title">
      <button type="button" className="dialog-close" aria-label="Close" onClick={() => dialog.current?.close()}>×</button>
      <h2 id="limit-title">You’ve used today’s free scans</h2>
      <p>
        Create a free account to get <strong>{usage?.account_limit ?? 25} scans a day</strong> and save the reports you want to keep.
      </p>
      <div className="limit-actions">
        <Link className="limit-primary" href={`/signup${query}`}>Sign up free</Link>
        <Link className="limit-secondary" href={`/login${query}`}>Log in</Link>
      </div>
      <p className="limit-note">
        {resetAt ? `Or come back at ${resetAt}, when your free scans reset.` : 'Or come back tomorrow, when your free scans reset.'}
      </p>
    </dialog>
  );
}

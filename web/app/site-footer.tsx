'use client';

import Link from 'next/link';
import { useRef, useState } from 'react';
import { postJSON } from '../lib/api';

export function SiteFooter() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [message, setMessage] = useState('');
  const [email, setEmail] = useState('');
  const [status, setStatus] = useState<'idle' | 'sending' | 'sent'>('idle');
  const [error, setError] = useState('');

  const open = () => {
    if (status === 'sent') setStatus('idle');
    setError('');
    dialog.current?.showModal();
  };
  const send = async () => {
    setStatus('sending');
    setError('');
    try {
      await postJSON('/api/bug-reports', { message, email, page: location.pathname });
      setMessage('');
      setStatus('sent');
    } catch (reason) {
      setStatus('idle');
      setError(reason instanceof Error ? reason.message : 'Could not send the report.');
    }
  };

  return (
    <footer className="site-footer">
      <nav aria-label="About and help">
        <b>Odlin</b>
        <Link href="/about">About Odlin</Link>
        <button type="button" onClick={open}>Report a bug</button>
        <Link href="/privacy">Privacy</Link>
        <Link href="/terms">Terms</Link>
      </nav>
      <dialog ref={dialog} className="bug-dialog" aria-labelledby="bug-title">
        <h2 id="bug-title">Report a bug</h2>
        {status === 'sent' ? (
          <>
            <output>Thanks. Your report was sent.</output>
            <div className="bug-actions">
              <button type="button" className="send" onClick={() => dialog.current?.close()}>Close</button>
            </div>
          </>
        ) : (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void send();
            }}
          >
            <label htmlFor="bug-message">What went wrong?</label>
            <textarea id="bug-message" required minLength={10} maxLength={2000} rows={5} value={message} onChange={(event) => setMessage(event.target.value)} />
            <label htmlFor="bug-email">Email, if you’d like a reply (optional)</label>
            <input id="bug-email" type="email" maxLength={200} value={email} onChange={(event) => setEmail(event.target.value)} />
            {error && <p role="alert" className="bug-error">{error}</p>}
            <div className="bug-actions">
              <button type="button" onClick={() => dialog.current?.close()}>Cancel</button>
              <button type="submit" className="send" disabled={status === 'sending'}>{status === 'sending' ? 'Sending…' : 'Send report'}</button>
            </div>
          </form>
        )}
      </dialog>
    </footer>
  );
}

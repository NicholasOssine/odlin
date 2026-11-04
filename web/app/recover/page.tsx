'use client';

import Link from 'next/link';
import { useState } from 'react';
import { postJSON } from '../../lib/api';
import type { User } from '../../lib/user';
import { Bar } from '../bar';

export default function Recover() {
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [step, setStep] = useState<'email' | 'code' | 'done'>('email');
  const [username, setUsername] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  function send<T>(path: string, body: object, then: (result: T) => void) {
    setBusy(true);
    setError('');
    void postJSON<T>(path, body)
      .then(then)
      .catch((reason: Error) => setError(reason.message))
      .finally(() => setBusy(false));
  }
  const requestCode = () => send('/api/auth/recover', { email }, () => setStep('code'));

  return (
    <main className="shell auth-shell">
      <Bar />
      <section className="auth-card">
        <span className="eyebrow">ACCOUNT RECOVERY</span>
        {step === 'done' ? (
          <>
            <h1>You’re back in</h1>
            <p>Your new password is saved. Your username is <strong>{username}</strong>.</p>
            <Link className="auth-submit auth-continue" href="/">Continue</Link>
          </>
        ) : (
          <>
            <h1>{step === 'email' ? 'Recover your account' : 'Check your email'}</h1>
            <p>
              {step === 'email'
                ? 'We’ll email your username and a code to set a new password.'
                : `If an account uses ${email}, a code is on its way. It expires in 15 minutes.`}
            </p>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                if (step === 'email') requestCode();
                else
                  send<{ user: User }>('/api/auth/reset', { email, code, password }, ({ user }) => {
                    setUsername(user.username);
                    setStep('done');
                  });
              }}
            >
              {step === 'email' ? (
                <label key="email">
                  <span>Email</span>
                  <input type="email" value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="email" required />
                </label>
              ) : (
                <>
                  <label key="code">
                    <span>6-digit code</span>
                    <input value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))} inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required />
                  </label>
                  <label key="password">
                    <span>New password</span>
                    <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="new-password" minLength={8} maxLength={256} required />
                  </label>
                </>
              )}
              {error && <p className="auth-error" role="alert">{error}</p>}
              <button className="auth-submit" type="submit" disabled={busy}>
                {busy ? 'Please wait…' : step === 'email' ? 'Email me a code' : 'Set new password'}
              </button>
            </form>
            {step === 'code' && (
              <p className="auth-switch">
                Nothing arrived?{' '}
                <button type="button" className="auth-link" onClick={() => { setStep('email'); setCode(''); setError(''); }}>Try again in a minute</button>
              </p>
            )}
          </>
        )}
        <p className="auth-switch"><Link href="/login">Back to log in</Link></p>
      </section>
    </main>
  );
}

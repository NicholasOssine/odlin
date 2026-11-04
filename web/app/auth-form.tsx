'use client';

import Link from 'next/link';
import { Eye, EyeOff } from 'lucide-react';
import { useEffect, useState } from 'react';
import { apiRequest, postJSON } from '../lib/api';
import { Bar } from './bar';
import { GoogleButton } from './google-button';
import { useScanUsage } from './use-scan-usage';

function returnPath() {
  const next = new URLSearchParams(location.search).get('next');
  if (next) {
    try {
      const url = new URL(next, location.origin);
      if (url.origin === location.origin && ['/', '/account'].includes(url.pathname))
        return url.pathname + url.search + url.hash;
    } catch {}
  }
  return '/';
}

export default function AuthForm({ mode }: { mode: 'login' | 'signup' }) {
  const signup = mode === 'signup';
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [username, setUsername] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [next, setNext] = useState('/');
  const [google, setGoogle] = useState(false);
  const { usage, refresh } = useScanUsage();
  useEffect(() => {
    setNext(returnPath());
    const reason = new URLSearchParams(location.search).get('error');
    if (reason?.startsWith('google_')) {
      setError(reason === 'google_declined' ? 'Google sign-in was cancelled.' : reason === 'google_expired' ? 'That sign-in took too long. Try again.' : 'Google sign-in did not work. Try again.');
    }
    void apiRequest<{ google?: { available: boolean } }>('/api/accounts/providers')
      .then((providers) => setGoogle(Boolean(providers.google?.available)))
      .catch(() => setGoogle(false));
    void refresh();
  }, [refresh]);
  return (
    <main className="shell auth-shell">
      <Bar />
      <section className="auth-card">
        <span className="eyebrow">ODLIN ACCOUNT</span>
        <h1>{signup ? 'Create your account' : 'Welcome back'}</h1>
        <p>
          {signup
            ? `Get ${usage ? `${usage.account_limit} scans a day` : 'more daily scans'}, and save reports.`
            : 'Access your saved reports.'}
        </p>
        {google && (
          <>
            <GoogleButton next={next} />
            <div className="auth-divider"><span>or</span></div>
          </>
        )}
        <form
          onSubmit={(event) => {
            event.preventDefault();
            setShowPassword(false);
            setBusy(true);
            setError('');
            void postJSON(`/api/auth/${mode}`, signup ? { username, email, password } : { identifier: username, password })
              .then(() => {
                location.replace(returnPath());
              })
              .catch((reason: Error) => setError(reason.message))
              .finally(() => setBusy(false));
          }}
        >
          <label>
            <span>{signup ? 'Username' : 'Username or email'}</span>
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              minLength={3}
              maxLength={signup ? 20 : 254}
              pattern={signup ? '[A-Za-z0-9_]+' : undefined}
              title={signup ? 'Letters, numbers and underscores' : undefined}
              required
            />
          </label>
          {signup && (
            <label>
              <span>Email</span>
              <input
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                autoComplete="email"
                required
              />
            </label>
          )}
          <div className="password-field">
            <label htmlFor="account-password">Password</label>
            <div className="password-input">
            <input
              id="account-password"
              type={showPassword ? 'text' : 'password'}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete={signup ? 'new-password' : 'current-password'}
              maxLength={256}
              minLength={signup ? 8 : undefined}
              required
            />
              <button type="button" aria-label={showPassword ? 'Hide password' : 'Show password'} aria-controls="account-password" onClick={() => setShowPassword((visible) => !visible)}>
                {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
          </div>
          {!signup && (
            <Link className="auth-forgot" href="/recover">Forgot username or password?</Link>
          )}
          {error && <p className="auth-error" role="alert">{error}</p>}
          <button className="auth-submit" type="submit" disabled={busy}>
            {busy ? 'Please wait…' : signup ? 'Create account' : 'Log in'}
          </button>
        </form>
        <p className="auth-switch">
          {signup ? 'Already have an account?' : 'New to Odlin?'}{' '}
          <Link href={`${signup ? '/login' : '/signup'}?next=${encodeURIComponent(next)}`}>{signup ? 'Log in' : 'Sign up'}</Link>
        </p>
      </section>
    </main>
  );
}

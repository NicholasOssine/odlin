'use client';

import {
  CheckCircle2,
  ExternalLink,
  Link2,
  LogOut,
  Unlink,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { apiRequest } from '../../lib/api';
import { currentUser, type User } from '../../lib/user';
import { Bar } from '../bar';
import { OdlinMark } from '../mark';
import { ThemeChoices } from '../theme-choices';

type Providers = { lichess: { available: boolean } };

export default function AccountPage() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [providers, setProviders] = useState<Providers | null>(null);
  const [message, setMessage] = useState('');
  useEffect(() => {
    void Promise.all([
      currentUser(),
      apiRequest<Providers>('/api/accounts/providers'),
    ])
      .then(([nextUser, nextProviders]) => {
        if (!nextUser) {
          location.assign('/login');
          return;
        }
        setUser(nextUser);
        setProviders(nextProviders);
        const params = new URLSearchParams(location.search);
        if (params.get('linked') === 'lichess')
          setMessage('Lichess account connected.');
        if (params.get('error'))
          setMessage(
            'The chess account could not be connected. Please try again.',
          );
      })
      .catch((reason: Error) => setMessage(reason.message));
  }, []);
  if (user === undefined)
    return (
      <main className="shell">
        <Bar />
        <div className="waiting">
          <OdlinMark state="analyzing" />
          <span className="sr-only">Loading account</span>
        </div>
      </main>
    );
  if (!user) return null;
  const linked = user.accounts.find((account) => account.provider === 'lichess');
  return (
    <main className="shell">
      <Bar />
      <section className="account-page">
        <span className="eyebrow">YOUR ACCOUNT</span>
        <h1>{user.display_name}</h1>
        <p className="account-email">@{user.username} · {user.email}</p>
        {message && (
          <p className="account-message">
            <CheckCircle2 size={16} /> {message}
          </p>
        )}
        {(linked || providers?.lichess.available) && (
          <section className="block linked-section">
            <h2>Lichess account</h2>
            <div className="provider-list">
              <article>
                <div className="provider-name">
                  <span className="provider-mark" aria-hidden="true">♞</span>
                  <span>
                    <b>Lichess</b>
                    <small>{linked ? `Connected as ${linked.username}` : 'Not connected'}</small>
                  </span>
                </div>
                {linked ? (
                  <button
                    type="button"
                    className="act"
                    onClick={() => {
                      void apiRequest('/api/accounts/lichess', { method: 'DELETE' })
                        .then(() => currentUser())
                        .then(setUser)
                        .catch((reason: Error) => setMessage(reason.message));
                    }}
                  >
                    <Unlink size={15} /> Disconnect
                  </button>
                ) : (
                  <a className="act primary" href="/api/accounts/lichess/start">
                    <Link2 size={15} /> Connect <ExternalLink size={13} />
                  </a>
                )}
              </article>
            </div>
          </section>
        )}
        <ThemeChoices />
        <div className="account-exit">
          <button
            type="button"
            className="act logout"
            onClick={() => {
              void apiRequest('/api/auth/logout', { method: 'POST' }).then(() => {
                location.href = '/';
              });
            }}
          >
            <LogOut size={15} /> Log out
          </button>
        </div>
      </section>
    </main>
  );
}

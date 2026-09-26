'use client';

import { Settings } from 'lucide-react';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { currentUser, type User } from '../lib/user';
import { OdlinMark } from './mark';

export function Bar({
  here,
  session,
  onHome,
}: {
  here?: 'analysis';
  session?: User | null;
  onHome?: () => void;
}) {
  const [loadedUser, setUser] = useState<User | null | undefined>(undefined);
  useEffect(() => {
    if (session !== undefined) return;
    void currentUser()
      .then(setUser)
      .catch(() => setUser(null));
  }, [session]);
  const user = session === undefined ? loadedUser : session;
  return (
    <header className="bar brand-bar">
      <Link className="mark" href="/" aria-label="Odlin home" onClick={onHome}>
        <OdlinMark className="nav-mark" />
        <b>
          Odlin
        </b>
      </Link>
      <nav className="tabs" aria-label="Primary navigation">
        <Link
          className="nav-feature"
          href="/#analyze"
          onClick={onHome}
          aria-current={here === 'analysis' ? 'page' : undefined}
        >
          Player analysis
        </Link>
      </nav>
      <span className="nav-actions">
        {user ? (
          <Link
            className="accounts-button"
            href="/account"
            aria-label={`Account settings for ${user.display_name}`}
          >
            <Settings size={15} />
            <span>{user.display_name}</span>
          </Link>
        ) : user === null ? (
          <>
            <Link className="auth-pill" href="/login">Log in</Link>
            <Link className="auth-pill primary" href="/signup">Sign up</Link>
          </>
        ) : null}
      </span>
    </header>
  );
}

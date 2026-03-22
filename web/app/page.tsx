'use client';

import { useSyncExternalStore } from 'react';
import { Moon, Sun } from 'lucide-react';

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

function Theme() {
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

function Mark() {
  return (
    <span className="mark">
      <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
        <rect width="18" height="18" rx="2" fill="var(--raised)" />
        <rect x="0" y="0" width="9" height="9" fill="var(--dim)" />
        <rect x="9" y="9" width="9" height="9" fill="var(--dim)" />
      </svg>
      <b>Fairplay</b>
      <span>lab</span>
    </span>
  );
}

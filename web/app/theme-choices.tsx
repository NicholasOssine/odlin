'use client';

import { useSyncExternalStore } from 'react';

type ThemeChoice = 'system' | 'light' | 'dark';

function subscribeTheme(notify: () => void) {
  window.addEventListener('odlin-theme', notify);
  return () => window.removeEventListener('odlin-theme', notify);
}

function choiceSnapshot(): ThemeChoice {
  try {
    const stored = localStorage.getItem('odlin-theme');
    return stored === 'light' || stored === 'dark' ? stored : 'system';
  } catch {
    return 'system';
  }
}

function serverChoice(): ThemeChoice {
  return 'system';
}

function chooseTheme(choice: ThemeChoice) {
  const system = matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  document.documentElement.dataset.theme = choice === 'system' ? system : choice;
  try {
    if (choice === 'system') localStorage.removeItem('odlin-theme');
    else localStorage.setItem('odlin-theme', choice);
  } catch {}
  window.dispatchEvent(new Event('odlin-theme'));
}

const THEME_CHOICES = [
  { id: 'system', label: 'System', hint: 'Follow this device' },
  { id: 'light', label: 'Light', hint: 'Light surfaces' },
  { id: 'dark', label: 'Dark', hint: 'Dark surfaces' },
] as const;

export function ThemeChoices() {
  const choice = useSyncExternalStore(subscribeTheme, choiceSnapshot, serverChoice);
  return (
    <fieldset className="theme-choices">
      <legend>Mode</legend>
      {THEME_CHOICES.map(({ id, label, hint }) => (
        <button key={id} type="button" aria-pressed={choice === id} onClick={() => chooseTheme(id)}>
          <span className={`mode-preview ${id}`} aria-hidden="true"><i /><i /><i /></span>
          <b>{label}</b>
          <small>{hint}</small>
        </button>
      ))}
    </fieldset>
  );
}

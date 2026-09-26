'use client';

import { ArrowRight, ChessKnight, ChessPawn, Search, ShieldCheck } from 'lucide-react';
import { siteName } from '../lib/format';

export type Platform = 'chess.com' | 'lichess';

const platformOptions = [
  { id: 'chess.com', label: 'Chess.com', Icon: ChessPawn },
  { id: 'lichess', label: 'Lichess', Icon: ChessKnight },
] as const;

export function platformOf(value: string, fallback: Platform): Platform {
  const text = value.toLowerCase();
  if (text.includes('lichess.org')) return 'lichess';
  if (text.includes('chess.com')) return 'chess.com';
  return fallback;
}

export type FormState = {
  username: string;
  setUsername: (value: string) => void;
  platform: Platform;
  setPlatform: (value: Platform) => void;
  busy: boolean;
  onAnalyze: () => void;
};

export function AnalyzeForm({
  username,
  setUsername,
  platform,
  setPlatform,
  busy,
  onAnalyze,
  variant = 'hero',
}: FormState & { variant?: 'hero' | 'compact' }) {
  const chosen = platformOf(username, platform);
  return (
    <form
      className={variant === 'compact' ? 'analysis-form compact' : 'analysis-form'}
      onSubmit={(event) => {
        event.preventDefault();
        onAnalyze();
      }}
    >
      <div className="analysis-entry">
        <label>
          <span className="sr-only">Chess username or profile link</span>
          <Search size={20} />
          <input
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            placeholder={`Enter a ${siteName(chosen)} username…`}
            autoComplete="off"
            required
            disabled={busy}
          />
        </label>
        <button type="submit" disabled={busy}>
          Analyze <ArrowRight size={18} />
        </button>
      </div>
      <fieldset className="platform-toggle">
        <legend className="sr-only">Chess platform</legend>
        {platformOptions.map(({ id, label, Icon }) => (
          <button
            key={id}
            type="button"
            className={chosen === id ? 'on' : undefined}
            aria-pressed={chosen === id}
            onClick={() => setPlatform(id)}
          >
            <Icon size={16} aria-hidden="true" /> {label}
          </button>
        ))}
        {variant === 'hero' && (
          <span className="signup-note">
            <ShieldCheck size={13} /> No sign-up required
            <small>Public data only</small>
          </span>
        )}
      </fieldset>
    </form>
  );
}

import { ArrowRight } from 'lucide-react';
import { siteName } from '../lib/format';
import { AnalysisProgress } from './analysis-progress';
import { AnalyzeForm, type FormState } from './analyze-form';
import { ScanAllowance } from './scan-status';
import { Suggestions } from './suggestions';
import type { ScanUsage } from './use-scan-usage';

export type Saved = { id: string; username: string; platform: string };

export function Dashboard({
  form,
  loadingIndex,
  usage,
  error,
  suggestions,
  onSuggestion,
  saved,
  open,
}: {
  form: FormState;
  loadingIndex: number;
  usage: ScanUsage | null;
  error: string;
  suggestions: string[];
  onSuggestion: (name: string) => void;
  saved: Saved[];
  open: (id: string) => void;
}) {
  return (
    <section className="analysis-dashboard" id="analyze">
      <h1>Player analysis</h1>
      <AnalyzeForm {...form} variant="compact" />
      <ScanAllowance usage={usage} />
      {form.busy && <AnalysisProgress index={loadingIndex} />}
      {error && <p role="alert">{error}</p>}
      <Suggestions names={suggestions} onSelect={onSuggestion} />
      <section className="dashboard-library">
        <h2>Saved reports</h2>
        {saved.length ? (
          <ul>
            {saved.map((entry) => (
              <li key={entry.id}>
                <button type="button" disabled={form.busy} onClick={() => open(entry.id)}>
                  <strong>{entry.username}</strong>
                  <small>{siteName(entry.platform)}</small>
                  <ArrowRight size={16} aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        ) : <p>Save a player report to find it here later.</p>}
      </section>
    </section>
  );
}

'use client';

import { ShieldCheck } from 'lucide-react';
import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from '../lib/api';
import { fetchJob } from '../lib/jobs';
import type { Report } from '../lib/report';
import { CONTACT_EMAIL } from '../lib/site';
import { currentUser, type User } from '../lib/user';
import { AnalyzeForm, platformOf, type FormState, type Platform } from './analyze-form';
import { Bar } from './bar';
import { Dashboard, type Saved } from './dashboard';
import { Landing } from './landing';
import { PlayerReport } from './report';
import { ScanAllowance, ScanToast } from './scan-status';
import { useAnalysis } from './use-analysis';
import { useScanUsage } from './use-scan-usage';

export default function Home() {
  const [username, setUsername] = useState('');
  const [platform, setPlatform] = useState<Platform>('chess.com');
  const [report, setReport] = useState<Report | null>(null);
  const [initialPool, setInitialPool] = useState<string>();
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [sessionError, setSessionError] = useState('');
  const [saved, setSaved] = useState<Saved[]>([]);
  const { usage, refresh } = useScanUsage();
  const { analyze, busy, loadingIndex, error, setError, suggestions } = useAnalysis(setReport);

  const search = (name: string) => {
    const where = platformOf(name, platform);
    setReport(null);
    setInitialPool(undefined);
    setUsername(name);
    setPlatform(where);
    void analyze(name, where);
  };
  const show = useCallback((reading: Promise<Report>) => {
    void reading
      .then((result) => {
        setReport(result);
        setUsername(result.username);
        setPlatform(result.platform === 'lichess' ? 'lichess' : 'chess.com');
        setError('');
      })
      .catch((reason: Error) => setError(reason.message));
  }, [setError]);
  const openSaved = (id: string) =>
    show(apiRequest<{ report: Report }>(`/api/me/reports/${id}`).then((value) => value.report));
  const loadSession = useCallback(() => {
    setSessionError('');
    void currentUser()
      .then(async (next) => {
        setUser(next);
        if (next) setSaved((await apiRequest<{ reports: Saved[] }>('/api/me/reports')).reports);
      })
      .catch((reason: Error) => setSessionError(reason.message));
  }, []);

  useEffect(() => {
    loadSession();
  }, [loadSession]);
  useEffect(() => {
    const timer = setTimeout(() => void refresh(), busy ? 700 : 0);
    return () => clearTimeout(timer);
  }, [busy, refresh]);
  useEffect(() => {
    if (!report) return;
    const url = new URL(location.href);
    if (url.searchParams.get('report') === report.report_id) return;
    url.search = new URLSearchParams({ report: report.report_id }).toString();
    history.replaceState(history.state, '', url);
  }, [report]);
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const id = params.get('report');
    const player = params.get('player');
    if (player && player.length <= 150) {
      setUsername(player);
      setPlatform(platformOf(player, params.get('platform') === 'lichess' ? 'lichess' : 'chess.com'));
    }
    if (id && /^[a-f0-9]{32}$/.test(id)) {
      setInitialPool(params.get('pool') ?? undefined);
      show(fetchJob<Report>(`/api/analyses/${id}`));
    }
  }, [show]);

  const save = ({ report_id: id, username: name, platform: where }: Report) => {
    if (!user) {
      location.href = `/login?next=${encodeURIComponent(`/?report=${id}`)}`;
      return;
    }
    void apiRequest(`/api/me/reports/${id}`, { method: 'POST' })
      .then(() => setSaved([{ id, username: name, platform: where }, ...saved.filter((entry) => entry.id !== id)].slice(0, 8)))
      .catch((reason: Error) => setError(reason.message));
  };

  const form: FormState = { username, setUsername, platform, setPlatform, busy, onAnalyze: () => search(username) };
  const progress = { form, loadingIndex, error, suggestions, onSuggestion: search };
  return (
    <main className={report && !busy ? 'shell report-shell' : 'site-shell'}>
      <Bar here="analysis" session={user} onHome={() => { setReport(null); setError(''); }} />
      {user === undefined ? (
        <section className="analysis-dashboard" aria-live="polite">
          {sessionError ? (
            <p>{sessionError} <button type="button" onClick={loadSession}>Retry</button></p>
          ) : <p>Loading analysis…</p>}
        </section>
      ) : report && !busy ? (
        <div className="report-experience">
          <div className="report-search" id="analyze">
            <AnalyzeForm {...form} variant="compact" />
          </div>
          <ScanAllowance usage={usage} />
          {error && <p role="alert">{error}</p>}
          <PlayerReport
            key={report.report_id}
            report={report}
            initialPool={initialPool}
            onSave={save}
            isSaved={saved.some((entry) => entry.id === report.report_id)}
          />
          <p className="report-method">
            <ShieldCheck size={15} /> Treat this score as statistical context,
            never proof. <Link href="/about#score">How the score works</Link>
            {CONTACT_EMAIL && <>{' · '}<a href={`mailto:${CONTACT_EMAIL}?subject=Question about a report`}>Question this report</a></>}
          </p>
        </div>
      ) : user ? (
        <Dashboard {...progress} usage={usage} saved={saved} open={openSaved} />
      ) : (
        <Landing {...progress} />
      )}
      <ScanToast usage={usage} busy={busy} />
    </main>
  );
}

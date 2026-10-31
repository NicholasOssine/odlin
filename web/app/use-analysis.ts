import { useCallback, useEffect, useRef, useState } from 'react';
import { ScanLimitError } from '../lib/api';
import { JobError, runJob } from '../lib/jobs';
import type { Report } from '../lib/report';
import { loadingSteps } from './analysis-progress';
import type { Platform } from './analyze-form';

export function useAnalysis(onReport: (report: Report) => void) {
  const [busy, setBusy] = useState(false);
  const [loadingIndex, setLoadingIndex] = useState(0);
  const [error, setError] = useState('');
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const controller = useRef<AbortController | null>(null);

  const analyze = useCallback(async (username: string, platform: Platform) => {
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    setBusy(true);
    setLoadingIndex(0);
    setError('');
    setSuggestions([]);
    try {
      onReport(await runJob<Report>('/api/analyses', { username, platform }, current.signal));
    } catch (reason) {
      if (current.signal.aborted || reason instanceof ScanLimitError) return;
      setError(reason instanceof Error ? reason.message : 'The analysis service did not answer.');
      if (reason instanceof JobError) setSuggestions(reason.suggestions);
    } finally {
      if (controller.current === current) setBusy(false);
    }
  }, [onReport]);

  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(
      () => setLoadingIndex((value) => Math.min(loadingSteps.length - 1, value + 1)),
      4200,
    );
    return () => clearInterval(timer);
  }, [busy]);
  return { analyze, busy, loadingIndex, error, setError, suggestions };
}

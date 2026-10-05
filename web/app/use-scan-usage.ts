import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from '../lib/api';

export type ScanUsage = {
  limit: number;
  remaining: number;
  reset_at: number;
  signed_in: boolean;
  account_limit: number;
};

export function useScanUsage() {
  const [usage, setUsage] = useState<ScanUsage | null>(null);
  const refresh = useCallback(async () => {
    try {
      setUsage(await apiRequest<ScanUsage>('/api/scan-usage'));
    } catch {
      setUsage(null);
    }
  }, []);
  useEffect(() => {
    if (!usage) return;
    const timer = setTimeout(() => void refresh(), Math.max(1000, usage.reset_at * 1000 - Date.now() + 250));
    return () => clearTimeout(timer);
  }, [usage, refresh]);
  return { usage, refresh };
}

import { useEffect, useRef, useState, type CSSProperties } from 'react';
import type { ScanUsage } from './use-scan-usage';

export function ScanAllowance({ usage }: { usage: ScanUsage | null }) {
  if (!usage || usage.remaining > 0 || !usage.signed_in) return null;
  return <p className="scan-allowance">No scans left today. They return at midnight UTC.</p>;
}

export function ScanToast({ usage, busy }: { usage: ScanUsage | null; busy: boolean }) {
  const [shown, setShown] = useState<{ usage: ScanUsage; key: number } | null>(null);
  const waiting = useRef(false);
  const seen = useRef(usage);
  useEffect(() => {
    if (busy) waiting.current = true;
  }, [busy]);
  useEffect(() => {
    if (usage === seen.current) return;
    seen.current = usage;
    if (!usage || !waiting.current) return;
    waiting.current = false;
    setShown({ usage, key: Date.now() });
  }, [usage]);
  return (
    <output className="scan-toast-slot">
      {shown && (
        <span key={shown.key} className="scan-toast" onAnimationEnd={() => setShown(null)}>
          <strong>{shown.usage.remaining}</strong> of {shown.usage.limit} scans left today
          <i style={{ '--left': shown.usage.remaining / shown.usage.limit } as CSSProperties} />
        </span>
      )}
    </output>
  );
}

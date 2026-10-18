'use client';

import { Flag, Puzzle } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { poolName, siteName } from '../lib/format';
import { reportURL, type Report } from '../lib/report';

export function ReportToSite({ report, pool }: { report: Report; pool: string }) {
  const [needsExtension, setNeedsExtension] = useState(false);
  const installed = useRef(false);
  useEffect(() => {
    const listen = (event: MessageEvent) => {
      if (event.source !== window || event.data?.type !== 'odlin:here') return;
      installed.current = true;
      setNeedsExtension(false);
    };
    window.addEventListener('message', listen);
    window.postMessage({ type: 'odlin:ping' }, location.origin);
    return () => window.removeEventListener('message', listen);
  }, []);
  const lichess = report.platform === 'lichess';
  const site = siteName(report.platform);
  const { scoring, recent_games: games } = report.pools[pool];
  const start = () => {
    setNeedsExtension(!installed.current && !document.documentElement.dataset.odlinExtension);
    const links = games.map((game) => game.url).filter(Boolean);
    const link = new URL(reportURL(report, pool));
    link.searchParams.set('player', report.username);
    link.searchParams.set('platform', report.platform);
    const text = [
      `Odlin, an automated analysis of public game history, ranks ${report.username}'s ${poolName(pool)} play at ${Math.floor(scoring.score ?? 0)}/100 against similarly rated players. This is a statistical signal, not proof.`,
      `Report: ${link}`,
      ...(links.length ? ['Recent games:', ...links] : []),
    ].join('\n');
    const name = encodeURIComponent(report.username);
    const page = lichess ? `https://lichess.org/report?username=${name}` : `https://www.chess.com/member/${name}`;
    window.open(`${page}#odlin=${encodeURIComponent(text)}`, '_blank', 'noopener');
  };
  return (
    <>
      <button type="button" className="act" onClick={start}>
        <Flag size={15} /> Report on {site}
      </button>
      {needsExtension && (
        <output className="report-note">
          <Puzzle size={18} aria-hidden="true" />
          <span><strong>Odlin extension not found</strong>Add it to have the {site} report filled in for you.</span>
        </output>
      )}
    </>
  );
}

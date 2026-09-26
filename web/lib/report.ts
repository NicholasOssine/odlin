import { word } from './format';

export type RatedGame = { date: string; rating: number };
export type TimeBin = { label: string; count: number };
export type Reason = {
  feature: string;
  value: number;
  direction: 'raises' | 'lowers';
  peer_percentile: number;
};

export type Distribution = { counts: number[]; min: number; max: number; margin: number };

export type PoolReport = {
  scoring: {
    score: number | null;
    state: string;
    reference_distribution?: Distribution;
  };
  reasons: Reason[];
  coverage: { games: number; eligible_clock_moves: number };
  rating_history: RatedGame[];
  histogram: TimeBin[];
  recent_games: { opponent: string; url: string }[];
};

export type Report = {
  report_id: string;
  username: string;
  avatar?: string | null;
  title?: string | null;
  platform: string;
  pool: string;
  source_status: string;
  rating_gap: { rapid: number; blitz: number; rapid_games: number; blitz_games: number } | null;
  pools: Record<string, PoolReport>;
};

export function outcome({ scoring }: PoolReport) {
  return word(scoring.score, scoring.state);
}

export function reportURL(report: Report, pool: string) {
  const query = new URLSearchParams({ report: report.report_id, pool });
  return `${location.origin}/?${query}`;
}

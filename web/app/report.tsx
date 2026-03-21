'use client';

export type Game = {
  id: string;
  date: string;
  rating: number;
  opponent_rating: number;
  opponent: string;
  score: number;
  expected_score: number;
  time_control: string;
  median_seconds: number | null;
  eligible_clock_moves: number;
  url: string;
};
export type Report = {
  username: string;
  pool: string;
  title?: string;
  report_id?: string;
  source_status: string;
  source_observed_at: number;
  status_observed_at: number;
  feature_cutoff_at: number;
  generated_at: number;
  feature_version: string;
  scoring: {
    score: number | null;
    score_interval_95?: number[];
    state: string;
    model_version: string | null;
    reference_count: number;
    rating_band?: number[];
    reference_distribution?: {
      counts: number[];
      min: number;
      max: number;
      mean: number;
      std: number;
      margin: number;
      z: number | null;
    };
  };
  coverage: {
    games: number;
    clock_games: number;
    eligible_clock_moves: number;
    clock_fraction: number;
    excluded_games: number;
  };
  pools?: {
    pool: string;
    selected: boolean;
    score: number | null;
    games: number;
  }[];
  reasons?: { feature: string; label: string; weight: number; group: string }[];
  standout_game?: {
    id: string;
    url: string;
    date: string;
    opponent: string;
    rating: number;
    opponent_rating: number;
    score: number;
    time_control: string;
    median_seconds: number | null;
    moves: number;
    deviation: number;
    tags: string[];
  } | null;
  evidence: {
    key: string;
    title: string;
    value: number | null;
    unit: string;
  }[];
  games: Game[];
  limitations: string[];
};

const WITHOUT_SCORE: Record<string, string> = {
  model_not_trained: 'No model yet',
  insufficient_data: 'Not enough games',
  insufficient_reference: 'No peer group',
  unsupported_pool: 'No model yet',
  research_cohort_account: 'Held out for research',
};

function num(value: number | null | undefined, digits = 1) {
  return value === null || value === undefined
    ? '—'
    : value.toLocaleString(undefined, { maximumFractionDigits: digits });
}
function day(value: number | string) {
  const at =
    typeof value === 'string' ? new Date(value) : new Date(value * 1000);
  return at.toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

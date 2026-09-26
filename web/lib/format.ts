export const MIXED_THRESHOLD = 75;
export const UNUSUAL_THRESHOLD = 98;

const WITHOUT_SCORE: Record<string, string> = {
  model_not_trained: 'No model yet',
  insufficient_data: 'Insufficient data',
  insufficient_reference: 'No peer group',
  unsupported_pool: 'No model yet',
  research_cohort_account: 'Held out for research',
  unvalidated_rating_band: 'Model unreliable here',
};

export function resultTone(score: number | null) {
  if (score === null) return 'neutral';
  return score >= UNUSUAL_THRESHOLD ? 'high' : score >= MIXED_THRESHOLD ? 'mixed' : 'typical';
}

export function word(score: number | null, state: string) {
  if (score === null && state === 'insufficient_data') return 'Limited game history';
  if (score === null) return WITHOUT_SCORE[state] || 'No score';
  return score >= UNUSUAL_THRESHOLD ? 'Unusual play patterns' : score >= MIXED_THRESHOLD ? 'Mixed signals' : 'Mostly typical play';
}

export function num(value: number | null | undefined, digits = 1) {
  return value === null || value === undefined
    ? '—'
    : value.toLocaleString(undefined, { maximumFractionDigits: digits });
}

export function day(value: string) {
  return new Date(value).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
}

export const siteName = (platform: string) => (platform === 'lichess' ? 'Lichess' : 'Chess.com');
export const poolName = (pool: string) => (pool === 'blitz' ? 'Blitz' : 'Rapid');

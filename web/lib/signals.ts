import { num } from './format';
import type { Reason } from './report';

export const signalNames: Record<string, string> = {
  account_age_log: 'Account age',
  active_day_fraction: 'Days active',
  opponent_repeat_share: 'Repeat opponents',
  median_seconds: 'Typical move time',
  time_iqr_ratio: 'Move-time spread',
  log_time_mad: 'Move-time variation',
  band_5_8_share: 'Moves taking 5–8 seconds',
  near_zero_share: 'Instant moves',
  scramble_share: 'Moves made low on the clock',
  forced_median: 'Time on forced moves',
  recapture_median: 'Time on recaptures',
  rating_reversal_rate: 'Rating direction changes',
  rating_gain: 'Rating change',
  rating_slope: 'Rating trend',
  rating_volatility: 'Rating swings',
  result_residual: 'Results relative to opponents’ ratings',
  win_rate: 'Win rate',
  positive_interval_share: 'How often rating increased',
  plateau_interval_share: 'How often rating stayed flat',
  performance_gap: 'Performance against rating',
  slow_minus_fast: 'Rapid rating against blitz',
  metronome_share: 'Games paced to the same few seconds',
  flat_stretch_share: 'Games with long evenly timed runs',
  flat_game_share: 'Evenly timed games',
  sharp_and_flat_share: 'Strong wins with even timing',
};

export function featureValue({ feature, value }: Reason) {
  const percentOf: Record<string, string> = {
    win_rate: 'of analyzed games won',
    active_day_fraction: 'of days in the analysis window active',
    opponent_repeat_share: 'opponent repetition rate',
    band_5_8_share: 'of eligible moves took 5–8 seconds',
    near_zero_share: 'of timed moves took 1 second or less',
    scramble_share: 'of timed moves began with 10% clock or less',
    positive_interval_share: 'of rating intervals ended higher',
    rating_reversal_rate: 'of meaningful rating changes reversed direction',
    plateau_interval_share: 'of rating intervals were approximately flat',
    metronome_share: 'of games spent most moves within one 2.5-second window',
    flat_stretch_share: 'of games had 14 moves in a row at a near-identical pace',
    flat_game_share: 'of games had very little change in move time',
    sharp_and_flat_share: 'of games were strong wins at an even pace',
  };
  if (percentOf[feature])
    return `${Math.round(value * 100)}% ${percentOf[feature]}`;
  if (feature === 'account_age_log') {
    const days = Math.expm1(value);
    return days >= 730
      ? `${num(days / 365, 1)} years`
      : `${Math.round(days)} days`;
  }
  if (
    feature === 'median_seconds' ||
    feature === 'forced_median' ||
    feature === 'recapture_median'
  )
    return `${num(value)} seconds per eligible move`;
  if (feature === 'time_iqr_ratio')
    return `${num(value, 2)}× the median move time`;
  if (feature === 'log_time_mad')
    return `${Math.round(Math.expm1(Math.abs(value)) * 100)}% relative move-time variation`;
  if (feature === 'performance_gap')
    return `${value >= 0 ? '+' : ''}${Math.round(value)} rating points, performance over rating`;
  if (feature === 'slow_minus_fast')
    return `${value >= 0 ? '+' : ''}${Math.round(value)} rating points, rapid over blitz`;
  if (feature === 'rating_slope')
    return `${value >= 0 ? '+' : ''}${num(value, 1)} rating points per game`;
  if (feature === 'rating_gain')
    return `${value >= 0 ? '+' : ''}${Math.round(value)} rating points across analyzed games`;
  if (feature === 'rating_volatility')
    return `${num(value, 1)} rating points of game-to-game variation`;
  if (feature === 'result_residual')
    return `${value >= 0 ? '+' : ''}${num(value, 2)} result points per game versus rating expectation`;
  return '';
}

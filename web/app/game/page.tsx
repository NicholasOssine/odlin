'use client';

import { type Spread } from '../parts';

type MoveRow = {
  ply: number;
  seconds: number;
  branching: number | null;
  obvious: boolean;
  forced: boolean;
  recapture: boolean;
  check: boolean;
  capture: boolean;
  eligible: boolean;
};
type Engine = {
  available: boolean;
  reason?: string;
  engine?: string;
  depth?: number;
  reviewed?: number;
  match_rate?: number;
  mean_loss?: number;
  clean_share?: number;
  moves?: { ply: number; match: boolean; loss: number }[];
};
type Side = {
  colour: string;
  username: string;
  rating: number;
  opponent: string;
  opponent_rating: number;
  score: number;
  median_seconds: number | null;
  timed_moves: number;
  eligible: boolean;
  moves: MoveRow[];
  features: Record<string, number | null>;
  scoring: {
    score: number | null;
    state: string;
    model_version: string | null;
    reference_count: number;
    reference_distribution?: Spread;
    contributions: { feature: string; label?: string; contribution: number }[];
  };
  engine: Engine | null;
};
type GameReport = {
  platform: string;
  url: string;
  pool: string;
  time_control: string;
  end_time: number;
  players: Record<string, { username: string; rating: number | null }>;
  sides: Record<string, Side>;
  selected: string;
  engine_available: boolean;
  limitations: string[];
  report_id?: string;
};

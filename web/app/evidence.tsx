import type { RatedGame, TimeBin } from '../lib/report';
import { MoveTimeChart } from './move-time-chart';
import { RatingChart } from './rating-chart';

export function Evidence({ games, bins }: { games: RatedGame[]; bins: TimeBin[] }) {
  const timed = bins.some((bin) => bin.count > 0);
  if (games.length < 2 && !timed) return null;
  return (
    <section className="evidence-panel">
      <h2>Recent games</h2>
      {games.length >= 2 && <RatingChart games={games} />}
      {timed && <MoveTimeChart bins={bins} />}
    </section>
  );
}

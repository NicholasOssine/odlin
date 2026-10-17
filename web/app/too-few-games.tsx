import { ArrowRight } from 'lucide-react';
import { poolName } from '../lib/format';

export function TooFewGames({ pool, games, moves, other, onSwitch }: { pool: string; games: number; moves: number; other?: string; onSwitch: (pool: string) => void }) {
  const name = poolName(pool);
  return (
    <div className="too-few">
      <h2>{games ? `Not enough ${name} games to score` : `No ${name} games to score`}</h2>
      <p>
        {!games
          ? `We found no rated ${name} games with move times.`
          : games < 15
            ? `We found ${games} rated ${name} ${games === 1 ? 'game' : 'games'}. A score needs at least 15.`
            : `These ${games} games are too short to compare: ${moves} timed moves of the 200 needed.`}
        {' '}The most recent day of play is not counted.
      </p>
      {other && (
        <button type="button" className="act primary" onClick={() => onSwitch(other)}>
          See the {poolName(other)} score <ArrowRight size={15} />
        </button>
      )}
    </div>
  );
}

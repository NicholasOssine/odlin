'use client';

import { useState } from 'react';
import { day } from '../lib/format';
import type { RatedGame } from '../lib/report';

export function RatingChart({ games }: { games: RatedGame[] }) {
  const [at, setAt] = useState<number | null>(null);
  const ratings = games.map((game) => game.rating);
  const low = Math.min(...ratings);
  const high = Math.max(...ratings);
  const span = high - low || 1;
  const x = (index: number) => (100 * index) / (games.length - 1);
  const y = (rating: number) => (high === low ? 50 : 100 - (100 * (rating - low)) / span);
  const change = ratings[ratings.length - 1] - ratings[0];
  const shown = at === null ? null : games[at];
  return (
    <figure className="evidence-chart">
      <figcaption>
        <h3>Rating over time</h3>
        <span>
          {shown
            ? `${shown.rating} · ${day(shown.date)}`
            : `${change >= 0 ? '+' : ''}${change} over ${games.length} games`}
        </span>
      </figcaption>
      <div className="rating-plot">
        <div className="rating-axis" aria-hidden="true">
          <span>{high}</span>
          <span>{low}</span>
        </div>
        <div
          className="rating-area"
          onPointerLeave={() => setAt(null)}
          onPointerMove={(event) => {
            const box = event.currentTarget.getBoundingClientRect();
            const share = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
            setAt(Math.round(share * (games.length - 1)));
          }}
        >
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <polyline points={ratings.map((rating, index) => `${x(index)},${y(rating)}`).join(' ')} />
          </svg>
          {at !== null && shown && (
            <i style={{ left: `${x(at)}%`, top: `${y(shown.rating)}%` }} aria-hidden="true" />
          )}
        </div>
      </div>
      <div className="evidence-ends" aria-hidden="true">
        <span>{day(games[0].date)}</span>
        <span>{day(games[games.length - 1].date)}</span>
      </div>
      <table className="sr-only">
        <caption>Rating by game</caption>
        <tbody>
          {games.map((game, index) => (
            <tr key={index}><th>{day(game.date)}</th><td>{game.rating}</td></tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}

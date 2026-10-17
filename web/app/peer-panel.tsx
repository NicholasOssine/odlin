import type { Reason } from '../lib/report';
import { featureValue, signalNames } from '../lib/signals';

function PeerProfile({ reason }: { reason: Reason }) {
  const percentile = reason.peer_percentile;
  return (
    <li className="peer-profile">
      <div>
        <strong>{signalNames[reason.feature]}</strong>
        <span>{featureValue(reason)}</span>
        <small>{reason.direction === 'raises' ? 'Raised the score' : 'Lowered the score'}</small>
      </div>
      <div className="peer-track" aria-hidden="true">
        <i style={{ left: `${percentile}%` }} />
      </div>
      <span className="peer-rank"><small>Percentile </small>{Math.round(percentile)}</span>
    </li>
  );
}

export function PeerPanel({ reasons }: { reasons: Reason[] }) {
  if (!reasons.length) return null;
  return (
    <section className="peer-panel">
      <h2>Compared with peers</h2>
      <ul>{reasons.map((reason) => <PeerProfile reason={reason} key={reason.feature} />)}</ul>
    </section>
  );
}

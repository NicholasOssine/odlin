'use client';

import { useEffect, useState } from 'react';
import { apiRequest } from '../../lib/api';
import { MIXED_THRESHOLD, poolName, siteName, UNUSUAL_THRESHOLD } from '../../lib/format';

type Rates = { closed: number | null; unmarked: number | null; titled: number | null };
type Model = {
  platform: string;
  pool: string;
  closed_accounts: number;
  unmarked_accounts: number;
  titled_accounts: number;
  rating_range: number[] | null;
  passed_release_checks: boolean;
  unusual: Rates;
  mixed_or_higher: Rates;
};

const percent = (value: number | null) => (value === null ? '—' : `${(100 * value).toFixed(value < 0.1 ? 1 : 0)}%`);
const name = (model: Model) => `${siteName(model.platform)} ${poolName(model.pool)}`;

function RateTable({ models, level, caption }: { models: Model[]; level: 'unusual' | 'mixed_or_higher'; caption: string }) {
  return (
    <div className="validation-scroll">
      <table className="validation-table">
        <caption>{caption}</caption>
        <thead>
          <tr><th scope="col">Model</th><th scope="col">Closed accounts</th><th scope="col">Other accounts</th><th scope="col">Titled players</th></tr>
        </thead>
        <tbody>
          {models.map((model) => (
            <tr key={name(model)}>
              <th scope="row">{name(model)}</th>
              <td>{percent(model[level].closed)}</td>
              <td>{percent(model[level].unmarked)}</td>
              <td>{percent(model[level].titled)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ValidationResults() {
  const [models, setModels] = useState<Model[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    apiRequest<{ models: Model[] }>('/api/validation')
      .then((body) => setModels(body.models))
      .catch(() => setFailed(true));
  }, []);
  if (failed || models?.length === 0) return <p>Test results are not available right now.</p>;
  if (!models) return <p>Loading test results…</p>;
  return (
    <>
      <p>Each model was tested on accounts it did not learn from. “Closed accounts” were later closed by the platform for fair-play violations. “Other accounts” carry no such mark, which does not prove they played fairly.</p>
      <RateTable models={models} level="unusual" caption={`Share scoring ${UNUSUAL_THRESHOLD} or higher (“Unusual play patterns”)`} />
      <RateTable models={models} level="mixed_or_higher" caption={`Share scoring ${MIXED_THRESHOLD} or higher (“Mixed signals” or above)`} />
      <p><strong>A high score is often wrong about an individual.</strong> Closed accounts are rare among real players, so many of the accounts that score high have not been closed.</p>
      <ul>
        {models.map((model) => (
          <li key={name(model)}>
            {name(model)}: {model.closed_accounts} closed, {model.unmarked_accounts.toLocaleString()} other and {model.titled_accounts} titled test accounts
            {model.rating_range && `, ratings ${model.rating_range[0]}–${model.rating_range[1]}`}
            {model.passed_release_checks ? '.' : '. Has not passed all of our release checks.'}
          </li>
        ))}
      </ul>
    </>
  );
}

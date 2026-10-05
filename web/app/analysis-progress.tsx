'use client';

import { useEffect, useRef } from 'react';
import { OdlinMark } from './mark';

export const loadingSteps = [
  'Fetching public game history…',
  'Analyzing rating and result patterns…',
  'Examining move-time patterns…',
  'Comparing behavioural signals…',
  'Calibrating the peer-relative score…',
];

export function AnalysisProgress({ index }: { index: number }) {
  const card = useRef<HTMLOutputElement>(null);
  useEffect(() => {
    card.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, []);
  return (
    <output className="analysis-progress" ref={card}>
      <OdlinMark state="analyzing" />
      <p key={index}>{loadingSteps[index]}</p>
      <div className="progress-steps" aria-hidden="true">
        {loadingSteps.map((step, i) => (
          <i key={step} className={i < index ? 'done' : i === index ? 'now' : undefined} />
        ))}
      </div>
      <small>
        Step {index + 1} of {loadingSteps.length}
      </small>
    </output>
  );
}

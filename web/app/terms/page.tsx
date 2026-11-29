import Link from 'next/link';
import { Bar } from '../bar';

export default function TermsPage() {
  return (
    <main className="shell legal-shell">
      <Bar />
      <article className="legal-page">
        <span className="eyebrow">TERMS &amp; RESPONSIBLE USE</span>
        <h1>Use the signal responsibly.</h1>
        <p className="legal-lead">Odlin provides statistical risk assessments from public chess data. It does not determine guilt.</p>
        <section>
          <h2>No cheating verdict</h2>
          <p>A score describes similarity to patterns associated with suspicious or publicly flagged accounts. False positives and false negatives are possible. Do not present a report as proof that a player cheated.</p>
        </section>
        <section>
          <h2>Acceptable use</h2>
          <p>Use reports for personal review, education, and good-faith analysis. Do not use the service to harass players, organize public accusations, evade platform rules, or automate punitive decisions.</p>
        </section>
        <section>
          <h2>Platform authority</h2>
          <p>Only Chess.com, Lichess, tournament organizers, and other relevant governing bodies can investigate and enforce their fair-play rules. Their decisions do not come from Odlin.</p>
        </section>
        <section>
          <h2>Availability</h2>
          <p>Public APIs, model coverage, and source data can be incomplete or change without notice. Reports may abstain when evidence or a validated peer group is insufficient.</p>
        </section>
        <Link className="text-link" href="/">Return home</Link>
      </article>
    </main>
  );
}

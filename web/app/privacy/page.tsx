import Link from 'next/link';
import { CONTACT_EMAIL } from '../../lib/site';
import { Bar } from '../bar';

export default function PrivacyPage() {
  return (
    <main className="shell legal-shell">
      <Bar />
      <article className="legal-page">
        <span className="eyebrow">PRIVACY</span>
        <h1>Privacy, plainly.</h1>
        <p className="legal-lead">Odlin analyzes public chess history. Creating an account is optional for analysis.</p>
        <section>
          <h2>What we process</h2>
          <p>For analysis, we process the public username, profile information, games, ratings, results, and clock data made available by Chess.com or Lichess. We keep the downloaded game history for a short time so repeat checks are fast, and generated reports so they can be reopened and shared.</p>
        </section>
        <section>
          <h2>If you create an account</h2>
          <p>We store your email address, username, a securely derived password hash, a short-lived recovery code if you ask for one, session records, connected chess-account identity, and reports you choose to save. OAuth access tokens are discarded after account ownership is verified.</p>
        </section>
        <section>
          <h2>Bug reports</h2>
          <p>If you send a bug report, we store what you wrote, the page you were on, and your email address if you add one.</p>
        </section>
        <section>
          <h2>Control and retention</h2>
          <p>You can clear saved reports and disconnect linked chess accounts from your account page. Operational and research observations may remain where needed for reproducibility, security, and model validation. Downloaded game history is deleted after about a week, and reports nobody has saved after about 30 days.</p>
        </section>
        {CONTACT_EMAIL &&
          <section>
            <h2>Contact</h2>
            <p>To ask what we hold about you, or to have a report or your data removed, email <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.</p>
          </section>
        }
        <section>
          <h2>Independent service</h2>
          <p>Odlin is not affiliated with Chess.com, Lichess, or FIDE. Their own privacy terms govern data handled on their platforms.</p>
        </section>
        <Link className="text-link" href="/">Return home</Link>
      </article>
    </main>
  );
}

import Link from 'next/link';
import { ArrowRight } from 'lucide-react';
import { MIXED_THRESHOLD, UNUSUAL_THRESHOLD } from '../../lib/format';
import { CONTACT_EMAIL } from '../../lib/site';
import { Bar } from '../bar';
import { OpenTarget } from './open-target';
import { ValidationResults } from './validation-results';

export default function AboutPage() {
  return (
    <main className="shell legal-shell">
      <Bar />
      <OpenTarget />
      <article className="legal-page about-page">
        <span className="eyebrow">ABOUT ODLIN</span>
        <h1>Know who you’re playing.</h1>
        <p className="legal-lead">Chess sites can study a player’s whole history. The person sitting across the board usually has only a hunch. Odlin gives everyone a clear, honest look at the same public games.</p>

        <section id="questions">
          <h2>Questions and answers</h2>
          <details>
            <summary>What does Odlin look at?</summary>
            <p>A player’s recent public rated games in Rapid and Blitz: who won, how their rating moved, how long they took over their moves, and details such as the age of the account.</p>
          </details>
          <details id="score">
            <summary>What does the score mean?</summary>
            <p>It compares one player with others of a similar rating, on the same site, at the same speed. A score of 80 means their history looks more unusual than about 80 in 100 of those players. It is not an 80% chance that they cheat.</p>
          </details>
          <details>
            <summary>What do the colours mean?</summary>
            <ul>
              <li><b className="band good">Green, under {MIXED_THRESHOLD}:</b> mostly typical play.</li>
              <li><b className="band mixed">Yellow, {MIXED_THRESHOLD} to {UNUSUAL_THRESHOLD - 1}:</b> mixed signals.</li>
              <li><b className="band high">Red, {UNUSUAL_THRESHOLD} and up:</b> unusual play patterns.</li>
            </ul>
          </details>
          <details>
            <summary>How often is it right?</summary>
            <p>Not always. It misses some cheaters and flags some honest players. Strong or fast-improving players can look unusual for good reasons. We test each model on accounts it has never seen, and show the results here.</p>
            <details className="test-results">
              <summary>See the test results</summary>
              <ValidationResults />
            </details>
          </details>
          <details>
            <summary>Why is there no score for some players?</summary>
            <p>There may be too few recent rated games, or too few similar players to compare against. We would rather show nothing than guess.</p>
          </details>
          <details>
            <summary>What does the browser extension read during a game?</summary>
            <p>The players’ names, and the clock to tell Blitz from Rapid. It never reads your moves or suggests any. During a Bullet game it shows the opponent’s Blitz score.</p>
          </details>
          <details>
            <summary>I think someone is cheating. What should I do?</summary>
            <p>Report them on Chess.com or Lichess. They can investigate and act; Odlin cannot.</p>
          </details>
        </section>

        <section id="disclaimer">
          <h2>Disclaimer</h2>
          <p>A score is not proof of cheating and can be wrong. Please don’t accuse or harass anyone because of it. Odlin is independent of Chess.com, Lichess and FIDE.</p>
          {CONTACT_EMAIL && <p>If a report about you looks wrong, or you want it removed, email <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.</p>}
        </section>
        <aside className="about-cta">
          <h2>Who did you just play?</h2>
          <p>Type their username and see how their games compare. Free, no sign-up needed.</p>
          <Link href="/#analyze">Check a player <ArrowRight size={18} aria-hidden="true" /></Link>
        </aside>
      </article>
    </main>
  );
}

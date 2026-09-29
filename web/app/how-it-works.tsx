import { ArrowRight } from 'lucide-react';

export function HowItWorks() {
  return (
    <section className="signals-section" id="how-it-works">
      <div className="section-heading">
        <span className="eyebrow">HOW IT WORKS</span>
        <h2>Compare a player’s recent games</h2>
        <p>
          Odlin compares public account history with players in the
          same rating range. The output is a peer-relative risk
          assessment—not a claim of guilt.
        </p>
      </div>
      <div className="signal-process">
        <article>
          <b>01</b>
          <h3>Read the history</h3>
          <p>
            Recent rated rapid and blitz games, results, ratings, clocks,
            opponents, and account context.
          </p>
        </article>
        <article>
          <b>02</b>
          <h3>Extract behaviour</h3>
          <p>
            The model compares results, changes in rating, and other patterns
            across rated games.
          </p>
        </article>
        <article>
          <b>03</b>
          <h3>Calibrate the score</h3>
          <p>
            The model response is ranked against independent unmarked
            accounts near the player&apos;s rating.
          </p>
        </article>
      </div>
      <a className="text-link" href="#interpretation">
        How to interpret a score <ArrowRight size={15} />
      </a>
    </section>
  );
}

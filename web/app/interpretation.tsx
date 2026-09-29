import { ShieldCheck } from 'lucide-react';

export function Interpretation() {
  return (
    <section className="interpretation-section" id="interpretation">
      <div className="section-heading">
        <span className="eyebrow">RESPONSIBLE INTERPRETATION</span>
        <h2>How to read a result</h2>
        <p>
          The score ranks a player’s recent history against accounts on the
          same site, in the same time control, at similar ratings.
        </p>
      </div>
      <div className="risk-bands">
        <article className="low">
          <b>23</b>
          <span>MOSTLY TYPICAL PLAY</span>
          <p>The model found few unusual patterns.</p>
        </article>
        <article className="mid">
          <b>80</b>
          <span>MIXED SIGNALS</span>
          <p>Some patterns differ from similar players.</p>
        </article>
        <article className="high">
          <b>94</b>
          <span>UNUSUAL PLAY PATTERNS</span>
          <p>The model found patterns that are uncommon among similar players.</p>
        </article>
      </div>
      <div className="responsibility-note">
        <ShieldCheck size={22} />
        <p>
          Statistical evidence can produce false positives. Unusual
          performance does not necessarily imply cheating. Do not publicly
          accuse somebody from an Odlin score alone; enforcement
          remains the responsibility of Chess.com, Lichess, or the relevant
          organization.
        </p>
      </div>
    </section>
  );
}

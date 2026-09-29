import { Sparkles } from 'lucide-react';

export function HeroCopy() {
  return (
    <div className="hero-copy">
      <img className="hero-mark" src="/hero-mark.svg" width={104} height={104} alt="" />
      <span className="hero-kicker">
        <Sparkles size={14} /> ACCOUNT-LEVEL RISK INTELLIGENCE
      </span>
      <h1>Know who you’re playing.</h1>
      <h2>Democratizing fair-play analysis.</h2>
      <p>
        Analyze a player&apos;s history and discover patterns associated
        with suspicious play.
      </p>
    </div>
  );
}

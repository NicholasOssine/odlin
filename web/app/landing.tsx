import { AnalysisProgress } from './analysis-progress';
import { AnalyzeForm, type FormState } from './analyze-form';
import { ExampleReport } from './example-report';
import { HeroCopy } from './hero-copy';
import { HowItWorks } from './how-it-works';
import { Interpretation } from './interpretation';
import { Suggestions } from './suggestions';

export function Landing({
  form,
  loadingIndex,
  error,
  suggestions,
  onSuggestion,
}: {
  form: FormState;
  loadingIndex: number;
  error: string;
  suggestions: string[];
  onSuggestion: (name: string) => void;
}) {
  return (
    <>
      <section className="hero" id="analyze">
        <HeroCopy />
        <div className="hero-action">
          <AnalyzeForm {...form} />
          {error && (
            <div className="notice">
              <p>{error}</p>
              <Suggestions names={suggestions} onSelect={onSuggestion} />
            </div>
          )}
        </div>
        {form.busy ? (
          <AnalysisProgress index={loadingIndex} />
        ) : (
          <a className="hero-scroll" href="#example">
            <span>See the analysis</span>
            <i />
          </a>
        )}
      </section>
      <div id="example" className="landing-content">
        <ExampleReport />
        <HowItWorks />
        <Interpretation />
        <section className="final-cta">
          <span className="eyebrow">RUN AN ANALYSIS</span>
          <h2>Something feel off?</h2>
          <p>Start with the account history. No sign-up required.</p>
          <AnalyzeForm {...form} />
        </section>
      </div>
    </>
  );
}

(function (root) {
  const SITE_URL = 'http://127.0.0.1:3000';
  const API_URL = 'http://127.0.0.1:8000/api';

  const WITHOUT_SCORE = {
    model_not_trained: 'No model yet',
    insufficient_data: 'Insufficient data',
    insufficient_reference: 'No peer group',
    unsupported_pool: 'No model yet',
    research_cohort_account: 'Held out for research',
    unvalidated_rating_band: 'Model unreliable here',
  };

  function tone(score) {
    if (score === null) return 'none';
    return score >= 98 ? 'high' : score >= 75 ? 'mixed' : 'good';
  }

  function word(score, state) {
    if (score === null && state === 'insufficient_data') return 'Limited game history';
    if (score === null) return WITHOUT_SCORE[state] || 'No score';
    return score >= 98 ? 'Unusual play patterns' : score >= 75 ? 'Mixed signals' : 'Mostly typical play';
  }

  function measurement(score, pool, state) {
    if (score === null && state === 'insufficient_data') return 'Limited rated game history';
    if (score === null) return '';
    const timeControl = pool === 'blitz' ? 'Blitz' : 'Rapid';
    return `${timeControl} · Model percentile among similarly rated players on this site`;
  }

  function summarize(job, speed) {
    const report = job.report;
    if (!report) return { job_id: job.job_id, status: job.status, message: job.message || '' };
    const pool = speed || report.pool;
    const { scoring, coverage, reasons } = report.pools[pool];
    const score = scoring.score;
    return {
      job_id: job.job_id,
      status: 'ready',
      username: report.username,
      platform: report.platform,
      avatar: report.avatar || null,
      title: report.title || null,
      pool,
      score: score === null ? null : Math.floor(score),
      state: scoring.state,
      games: coverage.games,
      cues: reasons.slice(0, 2).map(({ label, direction }) => ({ label, direction })),
    };
  }

  root.OdlinVerdict = { SITE_URL, API_URL, tone, word, measurement, summarize };
})(globalThis);

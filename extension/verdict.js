(function (root) {
  const WITHOUT_SCORE = {
    model_not_trained: 'No model yet',
    insufficient_data: 'Not enough moves',
    insufficient_reference: 'No peer group',
    unsupported_pool: 'No model yet',
    unsupported_platform: 'No model yet',
    research_cohort_account: 'Held out for research',
    engine_unavailable: 'Engine unavailable',
    unvalidated_rating_band: 'Model unreliable here',
  };

  function tone(score) {
    if (score === null) return 'none';
    return score >= 95 ? 'high' : score >= 75 ? 'watch' : 'good';
  }

  function word(score, state) {
    if (score === null) return WITHOUT_SCORE[state] || 'No rank';
    return score >= 95
      ? 'High risk'
      : score >= 75
        ? 'Elevated risk'
        : 'Low risk';
  }

  function summarize(job) {
    const report = job.report;
    if (!report)
      return {
        job_id: job.job_id,
        status: job.status,
        message: job.message || '',
      };
    const score = report.scoring.score;
    return {
      job_id: job.job_id,
      status: 'ready',
      username: report.username,
      platform: report.platform,
      pool: report.pool,
      games: report.coverage.games,
      score: score === null ? null : Math.floor(score),
      state: report.scoring.state,
    };
  }

  const api = { WITHOUT_SCORE, tone, word, summarize };
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.FairplayVerdict = api;
})(globalThis);

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np

T1_KEYS = [
    "t1_n_clock_games",
    "t1_med_fr_nt",
    "t1_cv_fr_nt",
    "t1_iqr_over_med_nt",
    "t1_frac_under1",
    "t1_frac_1_3",
    "t1_frac_3_10",
    "t1_frac_over30",
    "t1_entropy_nt",
    "t1_trivial_med",
    "t1_trivial_p75",
    "t1_opening_med",
    "t1_corr_time_branching",
    "t1_autocorr",
    "t1_game_med_cv",
    "t1_premove_rate",
    "t1_tt_freq",
    "t1_tt_med_spent",
    "t1_clockfrac_ply30",
    "t1_score_tt_vs_not",
    "t1_med_blitz",
    "t1_med_rapid",
]


def _utc_date(ts: int):
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).date()


def _nan_dict(keys):
    return {k: np.nan for k in keys}


def _safe_mean(x):
    x = np.asarray(x, dtype=float)
    return float(np.nanmean(x)) if x.size else np.nan


def _corr(a, b, min_n=100):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < min_n or a[m].std() < 1e-9 or b[m].std() < 1e-9:
        return np.nan
    return float(np.corrcoef(a[m], b[m])[0, 1])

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


def _trajectory(t: np.ndarray, r: np.ndarray):
    out = {
        "t0_gain_30d": np.nan,
        "t0_gain_90d": np.nan,
        "t0_gain_last50": np.nan,
        "t0_velocity_per100": np.nan,
        "t0_max_jump_7d": np.nan,
        "t0_volatility": np.nan,
    }
    n = len(r)
    if n < 10:
        return out
    t_last = t[-1]

    def rating_at_or_before(ts):
        idx = np.searchsorted(t, ts, side="right") - 1
        return r[idx] if idx >= 0 else np.nan

    for name, secs in (("t0_gain_30d", 30 * 86400), ("t0_gain_90d", 90 * 86400)):
        past = rating_at_or_before(t_last - secs)
        if np.isfinite(past) and (t_last - t[0]) >= secs * 0.8:
            out[name] = float(r[-1] - past)
    if n >= 30:
        k = min(50, n - 1)
        out["t0_gain_last50"] = float(r[-1] - r[-k - 1])
        w = r[-min(100, n) :]
        out["t0_velocity_per100"] = float(np.polyfit(np.arange(len(w)), w, 1)[0] * 100)
    if n >= 20:
        j = 0
        best = 0.0
        for i in range(n):
            while t[i] - t[j] > 7 * 86400:
                j += 1
            best = max(best, r[i] - r[j : i + 1].min())
        out["t0_max_jump_7d"] = float(best)
    if n >= 10:
        out["t0_volatility"] = float(np.std(np.diff(r)))
    return out

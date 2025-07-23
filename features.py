from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import timeparse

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


def _pool(stats_obj, key):
    d = (stats_obj or {}).get(key) or {}
    last = d.get("last") or {}
    best = d.get("best") or {}
    rec = d.get("record") or {}
    n = sum(int(rec.get(k) or 0) for k in ("win", "loss", "draw"))
    return last.get("rating"), last.get("rd"), best.get("rating"), n


def _tier0(profile, stats_obj, games: pd.DataFrame):
    f = {}
    last_ts = int(games["end_time"].max())
    first_ts = int(games["end_time"].min())

    joined = (profile or {}).get("joined")
    f["t0_account_age_days"] = (last_ts - joined) / 86400 if joined else np.nan
    f["t0_followers_log"] = float(np.log1p((profile or {}).get("followers") or 0))
    f["t0_is_premium"] = float((profile or {}).get("status") == "premium")

    br, brd, bb, bn = _pool(stats_obj, "chess_blitz")
    rr, rrd, rb, rn = _pool(stats_obj, "chess_rapid")
    f["t0_blitz_rating"], f["t0_blitz_rd"], f["t0_blitz_best"], f["t0_blitz_games"] = (
        br or np.nan,
        brd or np.nan,
        bb or np.nan,
        bn,
    )
    f["t0_rapid_rating"], f["t0_rapid_rd"], f["t0_rapid_best"], f["t0_rapid_games"] = (
        rr or np.nan,
        rrd or np.nan,
        rb or np.nan,
        rn,
    )

    total = 0
    for k, d in (stats_obj or {}).items():
        if isinstance(d, dict) and k.startswith("chess_"):
            rec = d.get("record") or {}
            total += sum(int(rec.get(x) or 0) for x in ("win", "loss", "draw"))
    f["t0_total_games_all"] = total or np.nan

    if br and rr:
        f["t0_pool_delta"] = rr - br
        f["t0_pool_delta_conf"] = (rr - br) * min(np.log1p(bn), np.log1p(rn))
    else:
        f["t0_pool_delta"] = np.nan
        f["t0_pool_delta_conf"] = np.nan

    n_blitz = int((games["time_class"] == "blitz").sum())
    n_rapid = int((games["time_class"] == "rapid").sum())
    f["t0_frac_blitz"] = n_blitz / len(games)
    primary = "blitz" if n_blitz >= n_rapid else "rapid"
    prim_rating = {"blitz": br, "rapid": rr}[primary]
    if not prim_rating:
        g = games[games["time_class"] == primary]
        prim_rating = float(g["own_rating"].dropna().iloc[-1]) if len(g) else np.nan
    f["t0_rating_primary"] = prim_rating

    g = games[games["time_class"] == primary].dropna(subset=["own_rating"])
    t = g["end_time"].to_numpy(dtype=float)
    r = g["own_rating"].to_numpy(dtype=float)
    f.update(_trajectory(t, r))

    gg = games.dropna(subset=["own_rating", "opp_rating"])
    if len(gg) >= 15:
        own = gg["own_rating"].to_numpy(float)
        opp = gg["opp_rating"].to_numpy(float)
        exp = 1.0 / (1.0 + 10 ** ((opp - own) / 400.0))
        resid = gg["score"].to_numpy(float) - exp
        f["t0_perf_resid_50"] = float(resid[-50:].mean())
        f["t0_perf_resid_all"] = float(resid.mean())
    else:
        f["t0_perf_resid_50"] = np.nan
        f["t0_perf_resid_all"] = np.nan

    f["t0_winrate"] = float((games["score"] == 1.0).mean())
    f["t0_avg_opp_delta"] = float((games["opp_rating"] - games["own_rating"]).mean())

    ups = games[(games["opp_rating"] - games["own_rating"]) >= 150]
    f["t0_upset_rate"] = float((ups["score"] == 1.0).mean()) if len(ups) >= 5 else np.nan
    wins = games[games["score"] == 1.0]
    f["t0_best_win_delta"] = float((wins["opp_rating"] - wins["own_rating"]).max()) if len(wins) else np.nan

    best = cur = 0
    for s in games["score"]:
        cur = cur + 1 if s == 1.0 else 0
        best = max(best, cur)
    f["t0_streak_max_win"] = best

    f["t0_my_timeout_rate"] = float(games["my_code"].isin(timeparse.LOSS_TIMEOUT).mean())
    f["t0_opp_timeout_rate"] = float(games["opp_code"].isin(timeparse.LOSS_TIMEOUT).mean())
    f["t0_opp_resign_rate"] = float((games["opp_code"] == "resigned").mean())

    span_days = max((last_ts - first_ts) / 86400, 1.0)
    days = pd.Series([_utc_date(ts) for ts in games["end_time"]])
    per_day = days.value_counts()
    f["t0_games_per_day"] = len(games) / span_days
    f["t0_active_days_frac"] = len(per_day) / span_days if span_days >= 2 else np.nan
    f["t0_burstiness"] = float(per_day.std() / per_day.mean()) if len(per_day) >= 5 else np.nan
    return f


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

from __future__ import annotations

import numpy as np

from .features import GROUPS
from .signals import FORM, PATTERNS, TEMPO, form_signals, pattern_signals, tempo_signals

CLASSIFIER = "pattern_blend"
ACCOUNT = [
    "account_age_log",
    "rating_gain",
    "rating_slope",
    "rating_volatility",
    "result_residual",
    "win_rate",
    "games_per_day",
    "active_day_fraction",
    "opponent_repeat_share",
    "positive_interval_share",
    "rating_reversal_rate",
    "plateau_interval_share",
    "balanced_volume",
]
TIMING = [
    "median_seconds",
    "time_iqr_ratio",
    "log_time_mad",
    "time_entropy",
    "band_5_8_share",
    "near_zero_share",
    "scramble_share",
    "forced_median",
    "recapture_median",
    "time_branch_correlation",
    "time_autocorrelation",
    "game_median_spread",
]
GAP = ["slow_minus_fast", "slow_minus_fast_weighted"]
INPUTS = ACCOUNT + TIMING + FORM + TEMPO + PATTERNS + GAP
MIN_POOL_GAMES = 20
for _name in FORM + GAP:
    GROUPS.setdefault(_name, "Account & results")


def rating_gap(pools):
    slow, fast = (pools or {}).get("rapid") or {}, (pools or {}).get("blitz") or {}
    out = dict.fromkeys(GAP)
    if not slow.get("rating") or not fast.get("rating"):
        return out
    support = min(slow.get("games") or 0, fast.get("games") or 0)
    gap = slow["rating"] - fast["rating"]
    out["slow_minus_fast"] = gap if support >= MIN_POOL_GAMES else None
    out["slow_minus_fast_weighted"] = gap * support / (support + 30)
    return out


def feature_row(snap):
    games = snap["games"]
    return (
        dict(snap["features"])
        | form_signals(games)
        | tempo_signals(games)
        | pattern_signals(games)
        | rating_gap(snap.get("cross_pool"))
    )


def table(rows, names=INPUTS):
    return np.array(
        [[np.nan if row.get(name) is None else row[name] for name in names] for row in rows], dtype=float
    )

from __future__ import annotations

import numpy as np
from scipy.special import ndtri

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


class PatternBlend:
    def __init__(self, linear, booster, forest, centre=None, spread=None):
        self.linear, self.booster, self.forest = linear, booster, forest
        self.centre, self.spread = centre, spread

    @staticmethod
    def _filled(x, medians, missing):
        gaps = np.isnan(x)
        return np.hstack([np.where(gaps, medians, x), gaps[:, missing]])

    def _transformed(self, x):
        linear = self.linear
        filled = self._filled(x, linear["medians"], np.array(linear["missing"], dtype=int))
        references = np.asarray(linear["references"])
        out = np.empty_like(filled, dtype=float)
        for column, quantiles in enumerate(linear["quantiles"]):
            quantiles, values = np.asarray(quantiles), filled[:, column]
            mapped = 0.5 * (
                np.interp(values, quantiles, references)
                - np.interp(-values, -quantiles[::-1], -references[::-1])
            )
            mapped[values + 1e-7 > quantiles[-1]] = 1
            mapped[values - 1e-7 < quantiles[0]] = 0
            out[:, column] = mapped
        edge = 1e-7 - np.spacing(1)
        return np.clip(ndtri(out), ndtri(edge), ndtri(1 - edge))

    def _randomised(self, x):
        forest = self.forest
        filled = self._filled(x, forest["medians"], forest["missing"]).astype(np.float32)
        rows = np.arange(len(x))[:, None]
        node = np.tile(forest["roots"], (len(x), 1))
        for _ in range(int(forest["depth"])):
            left = filled[rows, forest["feature"][node]] <= forest["threshold"][node]
            node = np.where(left, forest["left"][node], forest["right"][node])
        probability = np.clip(forest["value"][node].mean(axis=1), 1e-4, 1 - 1e-4)
        return np.log(probability / (1 - probability))

    def _parts(self, x):
        linear = self._transformed(x) @ np.asarray(self.linear["coef"]) + self.linear["intercept"]
        return [linear, self.booster.predict(x, raw_score=True, num_threads=4), self._randomised(x)]

    def margin(self, x):
        x = np.asarray(x, dtype=float)
        if len(x) == 0:
            return np.array([])
        return np.mean(
            [
                (part - centre) / spread
                for part, centre, spread in zip(self._parts(x), self.centre, self.spread)
            ],
            axis=0,
        )

    def contributions(self, x):
        x = np.asarray(x, dtype=float).reshape(1, -1)
        linear = (self._transformed(x)[0] * self.linear["coef"])[: x.shape[1]] / self.spread[0]
        boost = self.booster.predict(x, pred_contrib=True)[0][:-1] / self.spread[1]
        return (linear + boost) / 2

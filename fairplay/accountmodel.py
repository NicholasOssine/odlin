from __future__ import annotations

from pathlib import Path

import lightgbm as lgb
import numpy as np
from scipy.special import ndtri
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import QuantileTransformer

from .features import GROUPS
from .signals import FORM, PATTERNS, TEMPO, form_signals, pattern_signals, tempo_signals
from .storage import read_json, write_json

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
for _name in TEMPO + PATTERNS:
    GROUPS.setdefault(_name, "Move timing")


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


def fit_blend(x, y):
    x, y = np.asarray(x, dtype=float), np.asarray(y)
    linear = make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
        QuantileTransformer(n_quantiles=200, output_distribution="normal"),
        LogisticRegression(C=0.02, class_weight="balanced", max_iter=2000),
    ).fit(x, y)
    boost = lgb.LGBMClassifier(
        n_estimators=300,
        learning_rate=0.02,
        num_leaves=7,
        max_depth=3,
        min_child_samples=40,
        reg_lambda=10,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.7,
        class_weight="balanced",
        verbosity=-1,
        n_jobs=4,
        random_state=42,
    ).fit(x, y)
    trees = make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
        ExtraTreesClassifier(
            n_estimators=500,
            min_samples_leaf=15,
            max_features=0.5,
            class_weight="balanced",
            n_jobs=4,
            random_state=42,
        ),
    ).fit(x, y)
    model = PatternBlend.from_fitted(linear, boost.booster_, trees)
    parts = model._parts(x)
    model.centre = [float(np.mean(part)) for part in parts]
    model.spread = [float(np.std(part)) + 1e-9 for part in parts]
    return model


class PatternBlend:
    def __init__(self, linear, booster, forest, centre=None, spread=None):
        self.linear, self.booster, self.forest = linear, booster, forest
        self.centre, self.spread = centre, spread

    @classmethod
    def from_fitted(cls, linear, booster, trees):
        imputer, quantile, logistic = linear[0], linear[1], linear[2]
        stored = {
            "medians": np.nan_to_num(imputer.statistics_).tolist(),
            "missing": [] if imputer.indicator_ is None else imputer.indicator_.features_.tolist(),
            "quantiles": quantile.quantiles_.T.tolist(),
            "references": quantile.references_.tolist(),
            "coef": logistic.coef_[0].tolist(),
            "intercept": float(logistic.intercept_[0]),
        }
        offset, parts = 0, {name: [] for name in ["roots", "left", "right", "feature", "threshold", "value"]}
        for tree in (estimator.tree_ for estimator in trees[1].estimators_):
            own = np.arange(tree.node_count) + offset
            leaf = tree.children_left < 0
            counts = tree.value[:, 0, :]
            parts["roots"].append([offset])
            parts["left"].append(np.where(leaf, own, tree.children_left + offset))
            parts["right"].append(np.where(leaf, own, tree.children_right + offset))
            parts["feature"].append(np.where(leaf, 0, tree.feature))
            parts["threshold"].append(tree.threshold)
            parts["value"].append(counts[:, 1] / counts.sum(axis=1))
            offset += tree.node_count
        forest = {name: np.concatenate(values) for name, values in parts.items()}
        forest["medians"] = np.nan_to_num(trees[0].statistics_)
        forest["missing"] = np.array(
            [] if trees[0].indicator_ is None else trees[0].indicator_.features_, dtype=int
        )
        forest["depth"] = np.array(max(estimator.tree_.max_depth for estimator in trees[1].estimators_))
        return cls(stored, booster, forest)

    def save(self, directory: Path):
        write_json(
            directory / "blend.json", {"linear": self.linear, "centre": self.centre, "spread": self.spread}
        )
        self.booster.save_model(str(directory / "blend-boost.txt"))
        np.savez_compressed(directory / "blend-forest.npz", **self.forest)

    @classmethod
    def load(cls, directory: Path):
        stored = read_json(directory / "blend.json")
        with np.load(directory / "blend-forest.npz", allow_pickle=False) as arrays:
            forest = dict(arrays)
        return cls(
            stored["linear"],
            lgb.Booster(model_file=str(directory / "blend-boost.txt")),
            forest,
            stored["centre"],
            stored["spread"],
        )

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

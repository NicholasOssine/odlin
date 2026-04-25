from __future__ import annotations

import hashlib
import json
import pickle
import sys
import warnings
from pathlib import Path

import lightgbm as lgb
import numpy as np
from sklearn.ensemble import ExtraTreesClassifier, HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import QuantileTransformer, StandardScaler
from sklearn.svm import SVC

from fairplay.engine_features import CONTEXT_ENGINE_FEATURES, aggregate
from fairplay.features import ENGINE_FEATURES
from research.build_dataset import OUT

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")

CURRENT = [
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
ENGINE = ENGINE_FEATURES + CONTEXT_ENGINE_FEATURES
NULL = ["move_time_residual", "move_time_residual_spread", "match_z", "loss_residual", "clean_excess"]
GAP = ["slow_minus_fast", "slow_minus_fast_weighted"]
MIN_POOL_GAMES = 20


def load(name):
    with open(OUT / f"{name}.table.pkl", "rb") as handle:
        rows = pickle.load(handle)
    platform = "chesscom" if name.startswith("chess") else "lichess"
    cross_path = OUT / f"cross-{platform}.json"
    cross = json.loads(cross_path.read_text()) if cross_path.exists() else {}
    pool = name.rsplit("-", 1)[1]
    for row in rows:
        entry = cross.get(row["username"].lower())
        if entry:
            slow, fast = entry.get("rapid") or {}, entry.get("blitz") or {}
            if slow.get("rating") and fast.get("rating"):
                support = min(slow.get("games") or 0, fast.get("games") or 0)
                gap = slow["rating"] - fast["rating"]
                row["features"]["slow_minus_fast"] = gap if support >= MIN_POOL_GAMES else None
                row["features"]["slow_minus_fast_weighted"] = gap * support / (support + 30)
        if row["positions"]:
            row["features"].update(aggregate(row["positions"]))
    return rows, pool


def norm_member(row):
    return (
        row["label"] == 0
        and not row["title"]
        and row["role"] in {"train", "validation"}
        and hashlib.sha256(f"null:{row['account_id']}".encode()).digest()[0] < 52
    )


def table(rows, names):
    return np.array(
        [[np.nan if r["features"].get(n) is None else r["features"][n] for n in names] for r in rows],
        dtype=float,
    )


def linear(c=0.05):
    def build(x, y):
        model = make_pipeline(
            SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
            QuantileTransformer(n_quantiles=200, output_distribution="normal"),
            LogisticRegression(C=c, class_weight="balanced", max_iter=2000),
        )
        return model.fit(x, y).decision_function

    return build


def current_logistic(x, y):
    model = make_pipeline(
        SimpleImputer(strategy="constant", fill_value=0, keep_empty_features=True),
        StandardScaler(),
        LogisticRegression(C=0.2, class_weight="balanced", max_iter=500, random_state=42),
    )
    return model.fit(x, y).decision_function


def boosted(**options):
    def build(x, y):
        settings = (
            dict(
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
                n_jobs=8,
                random_state=42,
            )
            | options
        )
        model = lgb.LGBMClassifier(**settings).fit(x, y)
        return lambda z: model.predict_proba(z, raw_score=True)

    return build


def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def forest(kind, **options):
    def build(x, y):
        model = make_pipeline(
            SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True), kind(**options)
        ).fit(x, y)
        return lambda z: logit(model.predict_proba(z)[:, 1])

    return build


def mlp(x, y):
    positives = np.where(y == 1)[0]
    ix = np.r_[
        np.arange(len(y)), np.tile(positives, max(0, int((y == 0).sum() / max(1, len(positives))) // 2))
    ]
    models = [
        make_pipeline(
            SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
            QuantileTransformer(n_quantiles=200, output_distribution="normal"),
            MLPClassifier((32, 16), alpha=2.0, max_iter=300, random_state=s),
        ).fit(x[ix], y[ix])
        for s in range(3)
    ]
    return lambda z: logit(np.mean([m.predict_proba(z)[:, 1] for m in models], axis=0))


def svm(x, y):
    model = make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
        QuantileTransformer(n_quantiles=200, output_distribution="normal"),
        SVC(C=0.3, gamma=0.01, class_weight="balanced"),
    )
    return model.fit(x, y).decision_function


def blend(*builders):
    def build(x, y):
        parts = [b(x, y) for b in builders]
        scales = [(np.mean(p(x)), np.std(p(x)) + 1e-9) for p in parts]
        return lambda z: np.mean([(p(z) - m) / s for p, (m, s) in zip(parts, scales)], axis=0)

    return build


EXTRA_TREES = forest(
    ExtraTreesClassifier,
    n_estimators=500,
    min_samples_leaf=15,
    max_features=0.5,
    class_weight="balanced",
    n_jobs=8,
    random_state=42,
)
FOREST = forest(
    RandomForestClassifier,
    n_estimators=500,
    min_samples_leaf=15,
    max_features="sqrt",
    class_weight="balanced_subsample",
    n_jobs=8,
    random_state=42,
)
HIST = forest(
    HistGradientBoostingClassifier,
    learning_rate=0.02,
    max_iter=300,
    max_leaf_nodes=7,
    min_samples_leaf=40,
    l2_regularization=10,
    class_weight="balanced",
    random_state=42,
)

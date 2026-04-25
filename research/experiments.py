from __future__ import annotations

import hashlib
import json
import pickle
import sys
import warnings
from pathlib import Path

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import QuantileTransformer, StandardScaler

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

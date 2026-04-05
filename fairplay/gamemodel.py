from __future__ import annotations

from pathlib import Path

import lightgbm as lgb
import numpy as np

from .ml import (
    MODEL_JOBS,
)
from .storage import read_json

GAME_ENGINE_FEATURES = [
    "game_top1_share",
    "game_top3_share",
    "game_mean_cp_loss",
    "game_median_cp_loss",
    "game_max_cp_loss",
    "game_clean_share",
    "game_only_move_match",
    "game_top1_streak",
    "game_quality_time_correlation",
    "game_quality_branch_correlation",
]
BANDED = [
    "game_top1_share",
    "game_top3_share",
    "game_mean_cp_loss",
    "game_median_cp_loss",
    "game_clean_share",
    "game_only_move_match",
]
GAME_BAND_FEATURES = [f"{name}_for_rating" for name in BANDED]
GAME_CONTEXT_FEATURES = ["game_rating", "game_rating_gap"]
QUALITY_CONTEXT = ["ply", "seconds", "branching", "clock_fraction", "material", "rating", "best_gap"]
GAME_QUALITY_FEATURES = [
    "game_quality_mean",
    "game_quality_std",
    "game_quality_q90",
    "game_better_than_expected_share",
    "game_quality_streak",
]
MIN_ENGINE_POSITIONS = 3


def correlation(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if len(a) < 4 or np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def engine_game_features(positions):
    features = {name: None for name in GAME_ENGINE_FEATURES}
    if len(positions) < MIN_ENGINE_POSITIONS:
        return features
    ordered = sorted(positions, key=lambda row: row.get("ply", 0))
    loss = np.array([row["cp_loss"] for row in ordered], dtype=float)
    top1 = np.array([row["top1"] for row in ordered], dtype=float)
    quality = -np.log1p(loss)
    streak = best = 0
    for value in top1:
        streak = streak + 1 if value else 0
        best = max(best, streak)
    only_move = [row["top1"] for row in ordered if row.get("best_gap", 0) >= 80]
    features.update(
        game_top1_share=float(top1.mean()),
        game_top3_share=float(np.mean([row["top3"] for row in ordered])),
        game_mean_cp_loss=float(loss.mean()),
        game_median_cp_loss=float(np.median(loss)),
        game_max_cp_loss=float(loss.max()),
        game_clean_share=float(np.mean(loss <= 10)),
        game_only_move_match=float(np.mean(only_move)) if only_move else None,
        game_top1_streak=float(best),
        game_quality_time_correlation=correlation(quality, np.log1p([row["seconds"] for row in ordered])),
        game_quality_branch_correlation=correlation(quality, np.log1p([row["branching"] for row in ordered])),
    )
    return features


def positions_index(engine_dir):
    index = {}
    for path in sorted(Path(engine_dir).glob("*.json")):
        blob = read_json(path)
        if not blob:
            continue
        by_game = {}
        for row in blob.get("positions", []):
            by_game.setdefault(row.get("game_id"), []).append(row)
        index[blob.get("account_id")] = by_game
    return index


def quality_matrix(positions):
    return np.array(
        [
            [row.get(key) if row.get(key) is not None else np.nan for key in QUALITY_CONTEXT]
            for row in positions
        ],
        dtype=float,
    )


def fit_quality_norm(positions, seed=42):
    if len(positions) < 2000:
        return None, None
    target = np.log1p([row["cp_loss"] for row in positions])
    model = lgb.LGBMRegressor(
        n_estimators=120,
        num_leaves=15,
        min_child_samples=60,
        learning_rate=0.08,
        n_jobs=MODEL_JOBS,
        verbosity=-1,
        random_state=seed,
    )
    model.fit(quality_matrix(positions), target)
    booster = model.booster_
    residual = target - booster.predict(quality_matrix(positions), num_threads=MODEL_JOBS)
    return booster, float(max(np.std(residual), 1e-6))


def quality_features(positions, norm, scale):
    features = {name: None for name in GAME_QUALITY_FEATURES}
    if norm is None or len(positions) < MIN_ENGINE_POSITIONS:
        return features
    ordered = sorted(positions, key=lambda row: row.get("ply", 0))
    expected = norm.predict(quality_matrix(ordered), num_threads=1)
    residual = (expected - np.log1p([row["cp_loss"] for row in ordered])) / scale
    streak = best = 0
    for value in residual:
        streak = streak + 1 if value > 0.5 else 0
        best = max(best, streak)
    features.update(
        game_quality_mean=float(np.mean(residual)),
        game_quality_std=float(np.std(residual)),
        game_quality_q90=float(np.quantile(residual, 0.9)),
        game_better_than_expected_share=float(np.mean(residual > 1)),
        game_quality_streak=float(best),
    )
    return features

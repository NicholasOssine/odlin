from __future__ import annotations

import math

import numpy as np

from .features import game_features

TIMING_SHAPES = [
    "median_seconds",
    "log_time_mad",
    "time_iqr_ratio",
    "time_entropy",
    "band_5_8_share",
    "near_zero_share",
    "time_branch_correlation",
    "time_autocorrelation",
    "forced_gap",
    "recapture_gap",
    "pace_drift",
]
FORM = [
    "performance_gap",
    "best_window_residual",
    "residual_spread",
    "stronger_residual",
    "upset_share",
    "draw_rate",
    "loss_rate",
    "quick_loss_share",
    "quick_win_share",
    "win_length_gap",
    "game_length",
    "residual_run",
    "peak_day_games",
    "increment_share",
    "opponent_gap",
]
TEMPO = (
    [f"{name}_mean" for name in TIMING_SHAPES]
    + [f"{name}_spread" for name in TIMING_SHAPES]
    + [
        "win_loss_time_gap",
        "hard_easy_time_ratio",
        "opening_time_share",
        "low_clock_move_share",
        "win_loss_complexity_gap",
    ]
)


def _mean(values):
    values = [v for v in values if v is not None and np.isfinite(v)]
    return float(np.mean(values)) if values else None


def _std(values):
    values = [v for v in values if v is not None and np.isfinite(v)]
    return float(np.std(values)) if len(values) > 1 else None


def performance_rating(games):
    share = (sum(g["score"] for g in games) + 0.5) / (len(games) + 1)
    return float(np.mean([g["opponent_rating"] for g in games])) + 400 * math.log10(share / (1 - share))


def form_signals(games):
    result = dict.fromkeys(FORM)
    if not games:
        return result
    residual = np.array([g["score"] - g["expected_score"] for g in games])
    wins = [g for g in games if g["score"] == 1]
    losses = [g for g in games if g["score"] == 0]
    run = best = 0
    for value in residual:
        run = run + 1 if value > 0 else 0
        best = max(best, run)
    window = min(10, len(games))
    days = {}
    for g in games:
        days[int(g["ended_at"] // 86400)] = days.get(int(g["ended_at"] // 86400), 0) + 1
    result.update(
        performance_gap=performance_rating(games) - float(np.mean([g["rating"] for g in games])),
        best_window_residual=float(np.convolve(residual, np.ones(window) / window, "valid").max()),
        residual_spread=float(np.std(residual)),
        stronger_residual=_mean(
            [g["score"] - g["expected_score"] for g in games if g["opponent_rating"] >= g["rating"] + 25]
        ),
        upset_share=sum(g["opponent_rating"] >= g["rating"] + 100 for g in wins) / len(games),
        draw_rate=sum(g["score"] == 0.5 for g in games) / len(games),
        loss_rate=len(losses) / len(games),
        quick_loss_share=_mean([g["total_moves"] <= 15 for g in losses]),
        quick_win_share=_mean([g["total_moves"] <= 15 for g in wins]),
        win_length_gap=_mean([g["total_moves"] for g in wins]) - _mean([g["total_moves"] for g in losses])
        if wins and losses
        else None,
        game_length=float(np.median([g["total_moves"] for g in games])),
        residual_run=best,
        peak_day_games=max(days.values()),
        increment_share=_mean([not g["time_control"].endswith("+0") for g in games]),
        opponent_gap=float(np.mean([g["opponent_rating"] - g["rating"] for g in games])),
    )
    return result


def tempo_signals(games):
    result = dict.fromkeys(TEMPO)
    if not games:
        return result
    shapes = [game_features(g) for g in games]
    for name in TIMING_SHAPES:
        values = [shape.get(name) for shape in shapes]
        result[f"{name}_mean"], result[f"{name}_spread"] = _mean(values), _std(values)
    eligible = [m for g in games for m in g["moves"] if m["eligible"]]
    moves = [m for g in games for m in g["moves"]]
    by_result = {
        score: [m for g in games if g["score"] == score for m in g["moves"] if m["eligible"]]
        for score in (0, 1)
    }
    if by_result[0] and by_result[1]:
        result["win_loss_time_gap"] = float(
            np.median(np.log1p([m["seconds"] for m in by_result[1]]))
            - np.median(np.log1p([m["seconds"] for m in by_result[0]]))
        )
    complexity = {
        score: _mean(
            [shape.get("time_branch_correlation") for g, shape in zip(games, shapes) if g["score"] == score]
        )
        for score in (0, 1)
    }
    if None not in complexity.values():
        result["win_loss_complexity_gap"] = complexity[1] - complexity[0]
    if eligible:
        low, high = np.quantile([m["branching"] for m in eligible], [1 / 3, 2 / 3])
        easy = [m["seconds"] for m in eligible if m["branching"] <= low]
        hard = [m["seconds"] for m in eligible if m["branching"] >= high]
        if easy and hard:
            result["hard_easy_time_ratio"] = float(np.log1p(np.median(hard)) - np.log1p(np.median(easy)))
    if moves:
        total = sum(m["seconds"] for m in moves)
        result["opening_time_share"] = (
            sum(m["seconds"] for m in moves if m["ply"] <= 16) / total if total else None
        )
        result["low_clock_move_share"] = float(
            np.mean([(m["clock_fraction"] if m["clock_fraction"] is not None else 1) <= 0.2 for m in moves])
        )
    return result

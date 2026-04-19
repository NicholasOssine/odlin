from __future__ import annotations

import math

import numpy as np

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

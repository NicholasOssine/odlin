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


def game_vectors(games):
    rows, previous = [], None
    for g in games:
        shape = game_features(g)
        pause = None if previous is None else math.log1p(max(0, g["ended_at"] - previous) / 3600)
        previous = g["ended_at"]
        rows.append(
            [
                g["score"],
                g["score"] - g["expected_score"],
                (g["opponent_rating"] - g["rating"]) / 400,
                g["rating"] / 1000,
                math.log1p(g["total_moves"]),
                pause,
            ]
            + [shape.get(name) for name in TIMING_SHAPES]
        )
    return np.array([[np.nan if v is None else v for v in row] for row in rows], dtype=np.float32)


DETECTORS = [
    "flat_game",
    "flat_stretch",
    "no_instant",
    "metronome",
    "slow_obvious",
    "flawless_run",
    "sharp_and_flat",
]
PATTERNS = [f"{name}_{kind}" for name in DETECTORS for kind in ("share", "count")] + [
    "flat_variation_low",
    "metronome_peak",
    "win_streak_flat",
    "short_long_split",
]


def _variation(seconds):
    values = np.asarray(seconds, dtype=float) + 0.1
    return float(values.std() / values.mean())


def game_patterns(game):
    moves = game["moves"][1:]
    seconds = [m["seconds"] for m in moves]
    middle = [m["seconds"] for m in moves if m["eligible"]]
    if len(seconds) < 14 or len(middle) < 10:
        return None
    variation = _variation(seconds)
    stretch = False
    for start in range(0, len(seconds) - 13):
        window = sorted(seconds[start : start + 14])[1:-1]
        if sum(v == 0 for v in window) < 4 and _variation(window) < 0.14:
            stretch = True
            break
    ordered = np.sort(np.asarray(middle, dtype=float))
    band_share = max(
        (float(np.sum((ordered >= low) & (ordered <= low + 2.5))) for low in ordered[ordered >= 3]),
        default=0.0,
    ) / len(ordered)
    easy = [m["seconds"] for m in moves if m["forced"] or m["recapture"]]
    other = [m["seconds"] for m in moves if m["eligible"] and not (m["forced"] or m["recapture"])]
    slow_obvious = (
        len(easy) >= 3
        and len(other) >= 5
        and np.median(easy) >= 3
        and np.median(easy) >= 0.8 * np.median(other)
    )
    instant = sum(v < 0.5 for v in seconds)
    strong_win = game["score"] == 1 and game["opponent_rating"] >= game["rating"] - 25
    flat = variation < 0.4
    return {
        "flat_game": flat,
        "flat_stretch": stretch,
        "no_instant": instant <= len(seconds) / 20,
        "metronome": band_share >= 0.5,
        "slow_obvious": bool(slow_obvious),
        "flawless_run": strong_win and game["total_moves"] >= 25,
        "sharp_and_flat": strong_win and variation < 0.6,
        "variation": variation,
        "band_share": band_share,
    }


def pattern_signals(games):
    result = dict.fromkeys(PATTERNS)
    found = [(g, p) for g in games for p in [game_patterns(g)] if p]
    if not found:
        return result
    for name in DETECTORS:
        hits = sum(p[name] for _, p in found)
        result[f"{name}_share"], result[f"{name}_count"] = hits / len(found), hits
    variations = sorted(p["variation"] for _, p in found)
    wins = [p["variation"] for g, p in found if g["score"] == 1]
    losses = [p["variation"] for g, p in found if g["score"] == 0]
    result.update(
        flat_variation_low=float(np.mean(variations[:5])),
        metronome_peak=float(np.mean(sorted((p["band_share"] for _, p in found), reverse=True)[:5])),
        win_streak_flat=float(np.mean(wins) - np.mean(losses)) if wins and losses else None,
        short_long_split=float(
            np.std([g["total_moves"] for g in games]) / max(1, np.mean([g["total_moves"] for g in games]))
        ),
    )
    return result

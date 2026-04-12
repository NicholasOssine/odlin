from __future__ import annotations

import time

import numpy as np

from .features import GROUPS, score_eligibility

PHRASES = {
    "account_age_log": "New account",
    "rating": "Rating level",
    "rating_gain": "Fast rating climb",
    "rating_slope": "Steep rating trend",
    "rating_volatility": "Unstable rating",
    "result_residual": "Results beat expectation",
    "win_rate": "High win rate",
    "longest_win_streak": "Long win streak",
    "games_per_day": "Playing frequency",
    "active_day_fraction": "Plays most days",
    "opponent_repeat_share": "Repeated opponents",
    "median_seconds": "Typical move time",
    "time_iqr_ratio": "Narrow move-time spread",
    "log_time_mad": "Even move times",
    "time_entropy": "Little timing variety",
    "band_5_8_share": "Move times cluster in one window",
    "near_zero_share": "Many instant moves",
    "scramble_share": "Low-clock scrambles",
    "forced_median": "Slow on forced moves",
    "recapture_median": "Slow on recaptures",
    "time_branch_correlation": "Time ignores position complexity",
    "time_autocorrelation": "Repeating move-time rhythm",
    "game_median_spread": "Same pace in every game",
    "residual_mean": "Off the expected pace",
    "residual_abs_mean": "Consistently off pace",
    "residual_std": "Erratic against the pace model",
    "residual_q10": "Unusually fast moments",
    "residual_q90": "Unusually slow moments",
    "residual_tail_share": "Frequent timing outliers",
    "residual_game_spread": "Pace shifts between games",
    "residual_top3_games": "A few games stand far out",
}
NEUTRAL = {
    "account_age_log": "Account age",
    "rating": "Rating level",
    "rating_gain": "Rating change",
    "rating_slope": "Rating trend",
    "rating_volatility": "Rating swings",
    "result_residual": "Results against expectation",
    "win_rate": "Win rate",
    "longest_win_streak": "Longest win streak",
    "games_per_day": "Games per day",
    "active_day_fraction": "Days active",
    "opponent_repeat_share": "Repeat opponents",
    "median_seconds": "Typical move time",
    "time_iqr_ratio": "Move-time spread",
    "log_time_mad": "Move-time variation",
    "time_entropy": "Timing variety",
    "band_5_8_share": "Moves in the 5–8 second window",
    "near_zero_share": "Instant moves",
    "scramble_share": "Low-clock scrambles",
    "forced_median": "Time on forced moves",
    "recapture_median": "Time on recaptures",
    "time_branch_correlation": "Time against position complexity",
    "time_autocorrelation": "Move-time rhythm",
    "game_median_spread": "Pace across games",
    "residual_mean": "Pace against the timing model",
    "residual_abs_mean": "Distance from expected pace",
    "residual_std": "Pace consistency",
    "residual_q10": "Fastest moments",
    "residual_q90": "Slowest moments",
    "residual_tail_share": "Timing outliers",
    "residual_game_spread": "Pace shift between games",
    "residual_top3_games": "Most unusual games",
}
SIGNALS = [
    ("evenness", "Metronomic timing"),
    ("clustered", "Move times in one window"),
    ("pace", "Faster than their norm"),
    ("surprise", "Beat a stronger opponent"),
    ("residual", "Off the expected pace"),
]


def flag_reasons(scoring, limit=4):
    values = [c for c in scoring.get("contributions", []) if c.get("feature") != "games_per_day"]
    raised = sorted(
        (c for c in values if c["contribution"] > 0), key=lambda c: c["contribution"], reverse=True
    )
    lowered = sorted((c for c in values if c["contribution"] < 0), key=lambda c: c["contribution"])
    score = scoring.get("score")
    if score is None:
        chosen = raised[:limit]
    elif score < 75:
        chosen = lowered[:limit]
    elif score < 95:
        chosen = raised[:2] + lowered[:2]
    else:
        chosen = raised[:limit]

    def phrase(c):
        fallback = PHRASES.get(c["feature"], c["feature"].replace("_", " "))
        return fallback if c["contribution"] > 0 else NEUTRAL.get(c["feature"], fallback)

    return [
        {
            "feature": c["feature"],
            "label": phrase(c),
            "value": c.get("value"),
            "direction": "raises" if c["contribution"] > 0 else "lowers",
            "group": GROUPS[c["feature"]],
        }
        for c in chosen
    ]


def standout(values):
    known = [v for v in values if v is not None]
    if len(known) < 5:
        return [0.0] * len(values)
    mean, deviation = float(np.mean(known)), float(np.std(known))
    if deviation < 1e-9:
        return [0.0] * len(values)
    return [0.0 if v is None else (v - mean) / deviation for v in values]


def standout_game(snap, residuals=None):
    games = snap["games"]
    measured = []
    for index, game in enumerate(games):
        moves = [m["seconds"] for m in game["moves"] if m["eligible"]]
        if len(moves) < 8:
            measured.append(None)
            continue
        logs = np.log1p(moves)
        residual = residuals[index] if residuals and index < len(residuals) else None
        measured.append(
            {
                "evenness": -float(np.median(np.abs(logs - np.median(logs)))),
                "clustered": float(np.mean([5 <= s <= 8 for s in moves])),
                "pace": -float(np.median(logs)),
                "surprise": float(game["score"] - game["expected_score"]),
                "residual": abs(residual) if residual is not None else None,
            }
        )
    if sum(row is not None for row in measured) < 5:
        return None
    scores = {key: standout([row[key] if row else None for row in measured]) for key, _ in SIGNALS}
    totals = []
    for index, row in enumerate(measured):
        if not row:
            totals.append(-9e9)
            continue
        weights = [
            (scores[key][index], 2 if key == "residual" else 1)
            for key, _ in SIGNALS
            if row.get(key) is not None
        ]
        totals.append(sum(z * w for z, w in weights) / sum(w for _, w in weights))
    pick = int(np.argmax(totals))
    game, row = games[pick], measured[pick]
    tags = sorted(
        ((scores[key][pick], name) for key, name in SIGNALS if row.get(key) is not None), reverse=True
    )
    return {
        "id": game["id"],
        "url": game["url"],
        "date": game["date"],
        "opponent": game["opponent"],
        "rating": game["rating"],
        "opponent_rating": game["opponent_rating"],
        "score": game["score"],
        "time_control": game["time_control"],
        "median_seconds": game["median_seconds"],
        "moves": sum(m["eligible"] for m in game["moves"]),
        "deviation": round(float(totals[pick]), 2),
        "tags": [name for z, name in tags[:2] if z >= 0.8],
    }


def pool_rank(report):
    s, c = report["scoring"], report["coverage"]
    return (s["score"] is not None, s["state"] != "insufficient_data", c["games"], c["eligible_clock_moves"])


def pool_summary(report, selected):
    s, c = report["scoring"], report["coverage"]
    return {
        "pool": report["pool"],
        "selected": selected,
        "score": s["score"],
        "score_interval_95": s.get("score_interval_95"),
        "state": s["state"],
        "games": c["games"],
        "eligible_clock_moves": c["eligible_clock_moves"],
    }


def build_report(snap, scorer=None):
    scoring = (
        scorer.score(snap)
        if scorer
        else {
            "score": None,
            "state": "model_not_trained" if score_eligibility(snap) else "insufficient_data",
            "model_version": None,
            "reference_count": 0,
            "contributions": [],
            "groups": [],
        }
    )
    moves = [m for g in snap["games"] for m in g["moves"] if m["eligible"]]
    edges = [0, 1, 2, 4, 8, 16, 32, 64, np.inf]
    counts, _ = np.histogram([m["seconds"] for m in moves], bins=edges)
    histogram = [
        {"label": f"{a}–{b}s" if np.isfinite(b) else "64s+", "count": int(n)}
        for a, b, n in zip(edges[:-1], edges[1:], counts)
    ]
    games = [
        {k: v for k, v in g.items() if k != "moves"}
        | {"eligible_clock_moves": sum(m["eligible"] for m in g["moves"])}
        for g in snap["games"]
    ]
    descriptions = {
        "median_seconds": (
            "Typical move time",
            "Median outside the first 16 plies, forced moves and low-clock positions. A timing habit is not evidence of assistance on its own.",
            "seconds",
        ),
        "rating_gain": (
            "Rating change",
            "Difference between first and last included PGN ratings. Strong new players and improving players can rise quickly.",
            "rating points",
        ),
        "result_residual": (
            "Results versus expectation",
            "Average result minus a simple Elo-style expectation from the PGN ratings. This is descriptive and imperfect for provisional ratings.",
            "score per game",
        ),
        "time_iqr_ratio": (
            "Timing dispersion",
            "Middle 50% of move times divided by their median (floor 1 second). Lower values mean more concentrated timing, not more certain misconduct.",
            "ratio",
        ),
    }
    evidence = [
        {
            "key": k,
            "title": title,
            "description": description,
            "unit": unit,
            "value": snap["features"].get(k),
            "group": GROUPS[k],
        }
        for k, (title, description, unit) in descriptions.items()
    ]
    residuals = scoring.pop("game_residuals", None)
    return {
        "username": snap["username"],
        "avatar": snap.get("avatar"),
        "reasons": flag_reasons(scoring),
        "standout_game": standout_game(snap, residuals),
        "trajectory_candidates": snap.get("trajectory_candidates", {}),
        "platform": snap["platform"],
        "pool": snap["pool"],
        "title": snap.get("title"),
        "status": "ready",
        "scoring": scoring,
        "coverage": snap["coverage"],
        "source_status": snap["source_status"],
        "status_observed_at": snap["status_observed_at"],
        "feature_cutoff_at": snap["feature_cutoff_at"],
        "source_observed_at": snap["source_observed_at"],
        "generated_at": time.time(),
        "feature_version": snap["feature_version"],
        "limitations": snap["limitations"],
        "evidence": evidence,
        "games": games,
        "histogram": histogram,
        "timing_points": [
            {"ply": m["ply"], "seconds": m["seconds"], "branching": m["branching"]}
            for m in moves[:: max(1, len(moves) // 400)][:400]
        ],
    }

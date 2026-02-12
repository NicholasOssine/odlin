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
    "games_per_day": "Heavy daily volume",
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
SIGNALS = [
    ("evenness", "Metronomic timing"),
    ("clustered", "Move times in one window"),
    ("pace", "Faster than their norm"),
    ("surprise", "Beat a stronger opponent"),
    ("residual", "Off the expected pace"),
]


def flag_reasons(scoring, limit=3):
    positive = sorted(
        (c for c in scoring.get("contributions", []) if c["contribution"] > 0),
        key=lambda c: c["contribution"],
        reverse=True,
    )[:limit]
    peak = positive[0]["contribution"] if positive else 1
    return [
        {
            "feature": c["feature"],
            "label": PHRASES.get(c["feature"], c["feature"].replace("_", " ")),
            "weight": round(c["contribution"] / peak, 3),
            "group": GROUPS[c["feature"]],
        }
        for c in positive
    ]


def pool_rank(report):
    s, c = report["scoring"], report["coverage"]
    return (s["score"] is not None, s["state"] != "insufficient_data", c["games"], c["eligible_clock_moves"])


def pool_summary(report, selected):
    s, c = report["scoring"], report["coverage"]
    return {
        "pool": report["pool"],
        "selected": selected,
        "score": s["score"],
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
    return {
        "username": snap["username"],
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

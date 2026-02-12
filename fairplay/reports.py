from __future__ import annotations

import time

import numpy as np

from .features import GROUPS, score_eligibility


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

from __future__ import annotations

import time

import numpy as np

from .accountmodel import rating_gap
from .features import TIME_BINS, score_eligibility
from .ml import MIXED_PERCENTILE, UNUSUAL_PERCENTILE, unscored

LABELS = {
    "account_age_log": ("New account", "Account age"),
    "rating_gain": ("Fast rating climb", "Rating change"),
    "rating_slope": ("Steep rating trend", "Rating trend"),
    "rating_volatility": ("Unstable rating", "Rating swings"),
    "rating_reversal_rate": ("Rating-direction reversals", "Rating-direction reversals"),
    "positive_interval_share": ("Rating intervals with gains", "Rating intervals with gains"),
    "plateau_interval_share": ("Flat rating intervals", "Flat rating intervals"),
    "result_residual": ("Results beat expectation", "Results against expectation"),
    "win_rate": ("High win rate", "Win rate"),
    "active_day_fraction": ("Plays most days", "Days active"),
    "opponent_repeat_share": ("Repeated opponents", "Repeat opponents"),
    "median_seconds": ("Typical move time", "Typical move time"),
    "time_iqr_ratio": ("Narrow move-time spread", "Move-time spread"),
    "log_time_mad": ("Even move times", "Move-time variation"),
    "band_5_8_share": ("Move times cluster in one window", "Moves in the 5–8 second window"),
    "near_zero_share": ("Many instant moves", "Instant moves"),
    "scramble_share": ("Low-clock scrambles", "Low-clock scrambles"),
    "forced_median": ("Slow on forced moves", "Time on forced moves"),
    "recapture_median": ("Slow on recaptures", "Time on recaptures"),
    "performance_gap": ("Performing far above rating", "Performance against rating"),
    "slow_minus_fast": ("Much stronger at slower chess", "Rapid against blitz rating"),
    "metronome_share": ("Same few seconds on most moves", "Moves in one narrow time band"),
    "flat_stretch_share": ("Long runs of evenly timed moves", "Runs of evenly timed moves"),
    "flat_game_share": ("Evenly timed games", "Evenly timed games"),
    "sharp_and_flat_share": ("Evenly timed strong wins", "Evenly timed strong wins"),
}
MINIMUM_REASONS, MAXIMUM_REASONS = 3, 4
NOTABLE_GAP = 300


def choose_reasons(score, contributions):
    shown = [
        c
        for c in contributions
        if c["feature"] in LABELS and c["value"] is not None and c["peer_percentile"] is not None
    ]
    raised = sorted((c for c in shown if c["contribution"] > 0), key=lambda c: -c["contribution"])
    lowered = sorted((c for c in shown if c["contribution"] < 0), key=lambda c: c["contribution"])
    if score is None or score >= UNUSUAL_PERCENTILE:
        chosen = raised[:MAXIMUM_REASONS]
    elif score < MIXED_PERCENTILE:
        chosen = lowered[:MAXIMUM_REASONS]
    else:
        chosen = raised[:2] + lowered[:2]
    others = sorted((c for c in shown if c not in chosen), key=lambda c: -abs(c["contribution"]))
    chosen += others[: max(0, MINIMUM_REASONS - len(chosen))]
    age = next((c for c in shown if c["feature"] == "account_age_log"), None)
    if age and age not in chosen:
        chosen = chosen[: MAXIMUM_REASONS - 1] + [age]
    return chosen


def flag_reasons(score, contributions):
    reasons = []
    for c in choose_reasons(score, contributions):
        raises = c["contribution"] > 0
        reasons.append(
            {
                "feature": c["feature"],
                "label": LABELS[c["feature"]][0 if raises else 1],
                "value": c["value"],
                "direction": "raises" if raises else "lowers",
                "peer_percentile": c["peer_percentile"],
            }
        )
    return reasons


def move_time_histogram(games):
    seconds = [m["seconds"] for g in games for m in g["moves"] if m["eligible"]]
    counts, _ = np.histogram(seconds, bins=TIME_BINS)
    labels = [f"{a}–{b}s" for a, b in zip(TIME_BINS[:-2], TIME_BINS[1:-1])] + ["64s+"]
    return [{"label": name, "count": int(count)} for name, count in zip(labels, counts)]


def rating_gap_note(pools):
    gap = rating_gap(pools)["slow_minus_fast"]
    if gap is None or gap < NOTABLE_GAP:
        return None
    slow, fast = pools["rapid"], pools["blitz"]
    return {
        "rapid": slow["rating"],
        "blitz": fast["rating"],
        "rapid_games": slow["games"],
        "blitz_games": fast["games"],
    }


def pool_rank(report):
    scoring, coverage = report["scoring"], report["coverage"]
    return (
        scoring["score"] is not None,
        scoring["state"] != "insufficient_data",
        coverage["games"],
        coverage["eligible_clock_moves"],
    )


def account_report(built):
    lead = max(built, key=pool_rank)
    details = ("scoring", "reasons", "coverage", "rating_history", "histogram", "recent_games")
    shared = {key: value for key, value in lead.items() if key not in details}
    return {**shared, "pools": {report["pool"]: {key: report[key] for key in details} for report in built}}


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
    if scorer:
        scoring = scorer.score(snap)
    else:
        scoring = unscored("model_not_trained" if score_eligibility(snap) else "insufficient_data")
    contributions = scoring.pop("contributions")
    games = snap["games"]
    return {
        "username": snap["username"],
        "avatar": snap["avatar"],
        "title": snap["title"],
        "platform": snap["platform"],
        "pool": snap["pool"],
        "source_status": snap["source_status"],
        "generated_at": time.time(),
        "scoring": scoring,
        "reasons": flag_reasons(scoring["score"], contributions),
        "rating_gap": rating_gap_note(snap["cross_pool"]),
        "coverage": snap["coverage"],
        "rating_history": [{"date": g["date"], "rating": g["rating"]} for g in games],
        "histogram": move_time_histogram(games),
        "recent_games": [{"opponent": g["opponent"], "url": g["url"]} for g in games[-3:][::-1]],
    }

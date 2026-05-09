from __future__ import annotations

import io
import math
import re
from datetime import UTC, datetime, timezone

import chess
import chess.pgn
import numpy as np

FEATURE_VERSION = "quick-clock-v1"
RESULTS = {"1-0", "0-1", "1/2-1/2"}
POOLS = {"rapid", "blitz"}
TIME_BINS = [0, 1, 2, 4, 8, 16, 32, 64, np.inf]
LOOKBACK_DAYS = (90, 180, 365, 730, None)
CONTEXT = [
    "ply",
    "branching",
    "capture",
    "check",
    "clock_fraction",
    "base",
    "increment",
    "material",
    "rating",
]
BASE_FEATURES = [
    "account_age_log",
    "rating",
    "rating_gain",
    "rating_slope",
    "rating_volatility",
    "result_residual",
    "win_rate",
    "longest_win_streak",
    "games_per_day",
    "active_day_fraction",
    "opponent_repeat_share",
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
RESIDUAL_FEATURES = [
    "residual_mean",
    "residual_abs_mean",
    "residual_std",
    "residual_q10",
    "residual_q90",
    "residual_tail_share",
    "residual_game_spread",
    "residual_top3_games",
]
FEATURES = BASE_FEATURES + RESIDUAL_FEATURES
GROUPS = {
    name: ("Account & results" if i < 11 else "Move timing") for i, name in enumerate(BASE_FEATURES)
} | {name: "Context-adjusted timing" for name in RESIDUAL_FEATURES}


def finite(value):
    return float(value) if value is not None and np.isfinite(value) else None


def mean(values):
    return finite(np.mean(values)) if len(values) else None


def median(values):
    return finite(np.median(values)) if len(values) else None


def corr(a, b):
    if len(a) < 5 or np.std(a) < 1e-8 or np.std(b) < 1e-8:
        return None
    return finite(np.corrcoef(a, b)[0, 1])


def elapsed(previous, current, increment, tolerance=1.0):
    if previous is None or current is None or current < 0:
        return None
    value = previous + increment - current
    if value < -tolerance or value > previous + increment + tolerance:
        return None
    return max(0.0, value)


def read_pgn(pgn):
    if not isinstance(pgn, str) or len(pgn) > 200_000:
        return None
    declared = re.search(r'\[Result\s+"([^"]+)"\]', pgn)
    if not declared or declared[1] not in RESULTS:
        return None
    game = chess.pgn.read_game(io.StringIO(pgn))
    if (
        not game
        or game.errors
        or game.headers.get("Result") not in RESULTS
        or game.headers.get("SetUp") == "1"
    ):
        return None
    if "BOT" in {game.headers.get("WhiteTitle"), game.headers.get("BlackTitle")}:
        return None
    return game


def timed_moves(game, color, base, increment):
    board = game.board()
    previous = {True: None, False: None}
    captured_on = None
    moves, total = [], 0
    for ply, node in enumerate(game.mainline(), 1):
        mover, move = board.turn, node.move
        capture = board.is_capture(move)
        clock = node.clock()
        if mover == color:
            total += 1
            seconds = elapsed(previous[mover], clock, increment)
            if seconds is not None:
                branching = board.legal_moves.count()
                moves.append(
                    {
                        "ply": ply,
                        "seconds": seconds,
                        "branching": branching,
                        "clock_fraction": min(2.0, previous[mover] / base),
                        "forced": branching == 1,
                        "recapture": capture and move.to_square == captured_on,
                        "eligible": ply > 16 and branching > 1 and previous[mover] > max(10, base * 0.1),
                    }
                )
        previous[mover] = clock
        captured_on = move.to_square if capture else None
        board.push(move)
    return moves, total


TRAJECTORY_FEATURES = [
    "longest_loss_streak",
    "positive_interval_share",
    "rating_reversal_rate",
    "plateau_interval_share",
    "balanced_volume",
]
ENGINE_FEATURES = [
    "engine_top1_share",
    "engine_top3_share",
    "engine_mean_cp_loss",
    "engine_median_cp_loss",
    "engine_clean_share",
    "engine_only_move_match",
    "engine_quality_time_correlation",
    "engine_quality_branch_correlation",
    "engine_top1_streak",
    "engine_quality_difficulty_area",
    "engine_quality_time_area",
    "engine_top3_game_clean_share",
    "engine_low_loss_game_share",
    "engine_game_quality_spread",
]
TRAJECTORY_CANDIDATES = TRAJECTORY_FEATURES


def account_trajectory(games):
    result = {name: None for name in TRAJECTORY_CANDIDATES}
    if not games:
        return result
    longest_loss = loss_run = 0
    wins = losses = 0
    for game in games:
        if game["score"] == 0:
            loss_run += 1
            losses += 1
        else:
            loss_run = 0
        wins += game["score"] == 1
        longest_loss = max(longest_loss, loss_run)
    ratings = np.array([game["rating"] for game in games], dtype=float)
    intervals = [chunk for chunk in np.array_split(ratings, min(5, len(ratings))) if len(chunk) >= 2]
    gains = [float(chunk[-1] - chunk[0]) for chunk in intervals]
    changes = np.diff(ratings)
    meaningful = [int(np.sign(change)) for change in changes if abs(change) >= 3]
    reversals = sum(left != right for left, right in zip(meaningful, meaningful[1:]))
    day_span = max(1, (games[-1]["ended_at"] - games[0]["ended_at"]) / 86400 + 1)
    games_per_day = len(games) / day_span
    result.update(
        longest_loss_streak=longest_loss,
        positive_interval_share=mean([gain > 0 for gain in gains]),
        rating_reversal_rate=reversals / (len(meaningful) - 1) if len(meaningful) > 1 else None,
        plateau_interval_share=mean([abs(gain) <= 10 for gain in gains]),
        balanced_volume=games_per_day * min(wins, losses) / max(1, wins + losses),
    )
    return result


def parse_game(raw, username):
    if raw.get("rules") != "chess" or not raw.get("rated") or raw.get("time_class") not in POOLS:
        return None
    control = re.fullmatch(r"(\d+)(?:\+(\d+))?", str(raw.get("time_control", "")))
    if not control or int(control[1]) <= 0:
        return None
    base, increment = int(control[1]), int(control[2] or 0)
    game = read_pgn(raw.get("pgn", ""))
    if not game or game.end().ply() > 1000:
        return None
    side = next(
        (s for s in ["white", "black"] if raw.get(s, {}).get("username", "").lower() == username), None
    )
    if side is None:
        return None
    white = side == "white"
    try:
        rating = int(game.headers["WhiteElo" if white else "BlackElo"])
        opponent_rating = int(game.headers["BlackElo" if white else "WhiteElo"])
        ended = float(raw["end_time"])
    except (KeyError, TypeError, ValueError):
        return None
    moves, total = timed_moves(game, white, base, increment)
    result = game.headers["Result"]
    return {
        "id": raw.get("uuid") or raw.get("url"),
        "url": raw.get("url", ""),
        "ended_at": ended,
        "date": datetime.fromtimestamp(ended, UTC).isoformat(),
        "rating": rating,
        "opponent_rating": opponent_rating,
        "opponent": raw["black" if white else "white"]["username"],
        "score": 0.5 if result == "1/2-1/2" else float((result == "1-0") == white),
        "expected_score": 1 / (1 + 10 ** (max(-1500, min(1500, opponent_rating - rating)) / 400)),
        "time_control": f"{base}+{increment}",
        "moves": moves,
        "total_moves": total,
        "median_seconds": median([m["seconds"] for m in moves if m["eligible"]]),
    }


def timing_shape(eligible):
    times = np.array([m["seconds"] for m in eligible])
    if not len(times):
        return {}
    counts, _ = np.histogram(times, bins=TIME_BINS)
    probabilities = counts[counts > 0] / len(times)
    logs = np.log1p(times)
    spread = np.percentile(times, 75) - np.percentile(times, 25)
    return {
        "median_seconds": median(times),
        "log_time_mad": median(abs(logs - np.median(logs))),
        "time_iqr_ratio": finite(spread / max(1, np.median(times))),
        "time_entropy": finite(-np.sum(probabilities * np.log2(probabilities))),
        "band_5_8_share": mean((times >= 5) & (times <= 8)),
        "time_branch_correlation": corr(logs, [m["branching"] for m in eligible]),
    }


def rhythm(eligible):
    logs = np.log1p([m["seconds"] for m in eligible])
    return corr(logs[:-1], logs[1:])


def result_features(games):
    ratings = np.array([g["rating"] for g in games], dtype=float)
    span = max(1, (games[-1]["ended_at"] - games[0]["ended_at"]) / 86400 + 1)
    several = len(games) > 1
    return {
        "rating": float(ratings[-1]),
        "rating_gain": float(ratings[-1] - ratings[0]),
        "rating_slope": finite(np.polyfit(np.arange(len(games)), ratings, 1)[0]) if several else None,
        "rating_volatility": finite(np.std(np.diff(ratings))) if several else None,
        "result_residual": mean([g["score"] - g["expected_score"] for g in games]),
        "win_rate": mean([g["score"] == 1 for g in games]),
        "games_per_day": len(games) / span,
        "active_day_fraction": len({int(g["ended_at"] // 86400) for g in games}) / span,
        "opponent_repeat_share": 1 - len({g["opponent"].lower() for g in games}) / len(games),
    }


def trajectory_features(games):
    ratings = np.array([g["rating"] for g in games], dtype=float)
    chunks = [chunk for chunk in np.array_split(ratings, min(5, len(ratings))) if len(chunk) >= 2]
    gains = [float(chunk[-1] - chunk[0]) for chunk in chunks]
    directions = [int(np.sign(change)) for change in np.diff(ratings) if abs(change) >= 3]
    reversals = sum(left != right for left, right in zip(directions, directions[1:]))
    span = max(1, (games[-1]["ended_at"] - games[0]["ended_at"]) / 86400 + 1)
    wins = sum(g["score"] == 1 for g in games)
    losses = sum(g["score"] == 0 for g in games)
    return {
        "positive_interval_share": mean([gain > 0 for gain in gains]),
        "rating_reversal_rate": reversals / (len(directions) - 1) if len(directions) > 1 else None,
        "plateau_interval_share": mean([abs(gain) <= 10 for gain in gains]),
        "balanced_volume": len(games) / span * min(wins, losses) / max(1, wins + losses),
    }


def account_features(games, age):
    features = {"account_age_log": age}
    if not games:
        return features
    moves = [m for g in games for m in g["moves"]]
    features.update(result_features(games), **trajectory_features(games))
    features.update(timing_shape([m for m in moves if m["eligible"]]))
    if moves:
        features.update(
            near_zero_share=mean([m["seconds"] <= 1 for m in moves]),
            scramble_share=mean([m["clock_fraction"] <= 0.1 for m in moves]),
            forced_median=median([m["seconds"] for m in moves if m["forced"]]),
            recapture_median=median([m["seconds"] for m in moves if m["recapture"]]),
        )
    rhythms = [rhythm([m for m in g["moves"] if m["eligible"]]) for g in games]
    features["time_autocorrelation"] = mean([value for value in rhythms if value is not None])
    medians = [g["median_seconds"] for g in games if g["median_seconds"] is not None]
    features["game_median_spread"] = finite(np.std(medians)) if medians else None
    return features


def snapshot(history, pool="rapid", cutoff=None, max_games=50):
    profile = history["profile"]
    username = profile["username"].lower()
    raw_games = history["games"]
    now = datetime.now(timezone.utc).timestamp()
    cutoff = min(float(cutoff or now), now)
    candidates = [
        g
        for g in raw_games
        if g.get("time_class") == pool
        and g.get("rules") == "chess"
        and g.get("rated")
        and 0 < g.get("end_time", 0) < cutoff
    ]
    if candidates:
        last = max(g["end_time"] for g in candidates)
        cutoff = min(cutoff, math.floor(last / 86400) * 86400)
    lookback_days = 90
    for horizon in (90, 180, 365, 730):
        lookback_days = horizon
        usable = sum(cutoff - horizon * 86400 <= g["end_time"] < cutoff for g in candidates)
        if usable >= 15:
            break
    seen, parsed, excluded = set(), [], 0
    for raw in sorted(candidates, key=lambda g: g["end_time"], reverse=True):
        identity = raw.get("uuid") or raw.get("url")
        if not identity or identity in seen or not cutoff - lookback_days * 86400 <= raw["end_time"] < cutoff:
            continue
        seen.add(identity)
        try:
            game = parse_game(raw, username)
        except (ValueError, TypeError, KeyError, OverflowError):
            game = None
        if game:
            parsed.append(game)
        else:
            excluded += 1
        if len(parsed) >= max_games:
            break
    games = list(reversed(parsed))
    features = {name: None for name in FEATURES}
    joined = profile.get("joined")
    features["account_age_log"] = math.log1p(max(0, (cutoff - joined) / 86400)) if joined else None
    all_moves = [m for g in games for m in g["moves"]]
    eligible = [m for m in all_moves if m["eligible"]]
    times = np.array([m["seconds"] for m in eligible])
    if games:
        ratings = np.array([g["rating"] for g in games])
        day_span = max(1, (games[-1]["ended_at"] - games[0]["ended_at"]) / 86400 + 1)
        streak = best = 0
        for g in games:
            streak = streak + 1 if g["score"] == 1 else 0
            best = max(streak, best)
        features.update(
            rating=float(ratings[-1]),
            rating_gain=float(ratings[-1] - ratings[0]),
            rating_slope=finite(np.polyfit(np.arange(len(games)), ratings, 1)[0]) if len(games) > 1 else None,
            rating_volatility=finite(np.std(np.diff(ratings))) if len(games) > 1 else None,
            result_residual=mean([g["score"] - g["expected_score"] for g in games]),
            win_rate=mean([g["score"] == 1 for g in games]),
            longest_win_streak=best,
            games_per_day=len(games) / day_span,
            active_day_fraction=len({int(g["ended_at"] // 86400) for g in games}) / day_span,
            opponent_repeat_share=1 - len({g["opponent"].lower() for g in games}) / len(games),
        )
    if len(times):
        counts, _ = np.histogram(times, bins=[0, 1, 2, 4, 8, 16, 32, 64, np.inf])
        probabilities = counts[counts > 0] / len(times)
        logs = np.log1p(times)
        features.update(
            median_seconds=median(times),
            time_iqr_ratio=finite(
                (np.percentile(times, 75) - np.percentile(times, 25)) / max(1, np.median(times))
            ),
            log_time_mad=median(abs(logs - np.median(logs))),
            time_entropy=finite(-np.sum(probabilities * np.log2(probabilities))),
            band_5_8_share=mean((times >= 5) & (times <= 8)),
            time_branch_correlation=corr(logs, [m["branching"] for m in eligible]),
        )
    if all_moves:
        features.update(
            near_zero_share=mean([m["seconds"] <= 1 for m in all_moves]),
            scramble_share=mean([m["clock_fraction"] <= 0.1 for m in all_moves]),
            forced_median=median([m["seconds"] for m in all_moves if m["forced"]]),
            recapture_median=median([m["seconds"] for m in all_moves if m["recapture"]]),
        )
    ac = []
    for g in games:
        ts = [math.log1p(m["seconds"]) for m in g["moves"] if m["eligible"]]
        c = corr(ts[:-1], ts[1:])
        if c is not None:
            ac.append(c)
    features["time_autocorrelation"] = mean(ac)
    medians = [g["median_seconds"] for g in games if g["median_seconds"] is not None]
    features["game_median_spread"] = finite(np.std(medians)) if medians else None
    total = sum(g["total_moves"] for g in games)
    return {
        "username": username,
        "account_id": str(profile.get("player_id", username)),
        "platform": history.get("platform", "chess.com"),
        "pool": pool,
        "feature_version": FEATURE_VERSION,
        "feature_cutoff_at": cutoff,
        "source_observed_at": min([o["fetched_at"] for o in history.get("observations", [])], default=now),
        "status_observed_at": history.get("observations", [{}])[0].get("fetched_at", now)
        if history.get("observations")
        else now,
        "source_status": profile.get("status", "unknown"),
        "title": profile.get("title"),
        "features": features,
        "games": games,
        "coverage": {
            "games": len(games),
            "clock_games": sum(bool(g["moves"]) for g in games),
            "valid_clock_moves": len(all_moves),
            "eligible_clock_moves": len(eligible),
            "clock_fraction": len(all_moves) / total if total else 0,
            "excluded_games": excluded,
            "invalid_clocks": sum(g["invalid_clocks"] for g in games),
        },
        "limitations": [
            "Last observed active UTC day excluded; up to 50 games from the preceding 90 days.",
            "First 16 plies are excluded from timing norms; this is a phase heuristic, not an opening-book lookup.",
            "Public enforcement labels do not establish engine assistance.",
            "No engine analysis. Clock intervals are estimates, not direct thinking-time measurements.",
        ],
    }


GAME_BASE = [
    "median_seconds",
    "log_time_mad",
    "time_iqr_ratio",
    "time_entropy",
    "band_5_8_share",
    "near_zero_share",
    "scramble_share",
    "time_branch_correlation",
    "time_autocorrelation",
    "forced_gap",
    "recapture_gap",
    "obvious_gap",
    "pace_drift",
    "result_residual",
]
GAME_RESIDUALS = [
    "game_residual_mean",
    "game_residual_abs_mean",
    "game_residual_std",
    "game_residual_q90",
    "game_residual_tail_share",
]
GAME_FEATURES = GAME_BASE + GAME_RESIDUALS
GAME_PHRASES = {
    "median_seconds": "Typical move time",
    "log_time_mad": "Even move times",
    "time_iqr_ratio": "Narrow move-time spread",
    "time_entropy": "Little timing variety",
    "band_5_8_share": "Move times cluster in one window",
    "near_zero_share": "Instant moves",
    "scramble_share": "Low-clock scrambles",
    "time_branch_correlation": "Time ignores position complexity",
    "time_autocorrelation": "Repeating move-time rhythm",
    "forced_gap": "No time saved on forced moves",
    "recapture_gap": "No time saved on recaptures",
    "obvious_gap": "Obvious moves take as long as hard ones",
    "pace_drift": "Pace shifts through the game",
    "result_residual": "Result beat expectation",
    "game_residual_mean": "Off the expected pace",
    "game_residual_abs_mean": "Consistently off pace",
    "game_residual_std": "Erratic against the pace model",
    "game_residual_q90": "Unusually slow moments",
    "game_residual_tail_share": "Frequent timing outliers",
}
MIN_GAME_MOVES = 12


def obvious(move):
    return bool(move.get("forced"))


def game_features(game):
    moves = game["moves"]
    eligible = [m for m in moves if m["eligible"]]
    if not moves:
        return {}
    features = timing_shape(eligible)
    if eligible:
        features["time_autocorrelation"] = rhythm(eligible)
        times = [m["seconds"] for m in eligible]
        half = len(times) // 2
        if half >= 3:
            features["pace_drift"] = finite(median(times[half:]) / max(0.5, median(times[:half])))
    features["near_zero_share"] = mean([m["seconds"] <= 1 for m in moves])
    free = median([m["seconds"] for m in eligible if not m["forced"]])
    for name, kind in [("forced_gap", "forced"), ("recapture_gap", "recapture")]:
        easy = median([m["seconds"] for m in moves if m[kind]])
        features[name] = None if free is None or easy is None else free - easy
    return features


def measured_coverage(games):
    moves = [m for g in games for m in g["moves"]]
    total = sum(g["total_moves"] for g in games)
    return {
        "games": len(games),
        "clock_games": sum(bool(g["moves"]) for g in games),
        "eligible_clock_moves": sum(m["eligible"] for m in moves),
        "clock_fraction": len(moves) / total if total else 0,
    }


def recent_games(candidates, username, cutoff, max_games):
    newest_first = sorted(candidates, key=lambda g: g["end_time"], reverse=True)
    seen, parsed, moves, position = set(), [], 0, 0
    for horizon in LOOKBACK_DAYS:
        start = 0 if horizon is None else cutoff - horizon * 86400
        while (
            position < len(newest_first)
            and len(parsed) < max_games
            and newest_first[position]["end_time"] >= start
        ):
            raw = newest_first[position]
            position += 1
            identity = raw.get("uuid") or raw.get("url")
            if not identity or identity in seen or raw["end_time"] >= cutoff:
                continue
            seen.add(identity)
            try:
                game = parse_game(raw, username)
            except (ValueError, TypeError, KeyError, OverflowError):
                game = None
            if game:
                parsed.append(game)
                moves += sum(m["eligible"] for m in game["moves"])
        if len(parsed) >= max_games or (len(parsed) >= 15 and moves >= 200):
            break
    return parsed[::-1]


def move_rows(game):
    rows = []
    for move in game.get("display_moves", game["moves"]):
        rows.append(
            {
                "ply": move["ply"],
                "san": move.get("san"),
                "seconds": move.get("seconds"),
                "branching": move.get("branching"),
                "obvious": obvious(move),
                "forced": bool(move.get("forced")),
                "recapture": bool(move.get("recapture")),
                "check": bool(move.get("check")),
                "capture": bool(move.get("capture")),
                "eligible": bool(move.get("eligible")),
                "clock_fraction": move.get("clock_fraction"),
                "clock_before": move.get("clock_before"),
                "clock_after": move.get("clock_after"),
            }
        )
    return rows


def game_eligibility(game):
    return sum(m["eligible"] for m in game["moves"]) >= MIN_GAME_MOVES


def score_eligibility(snap):
    c = snap["coverage"]
    return (
        c["games"] >= 15
        and c["clock_games"] >= 15
        and c["eligible_clock_moves"] >= 200
        and c["clock_fraction"] >= 0.7
    )


def with_games_recomputed(snap, games):
    snap = dict(snap)
    snap["games"] = games
    features = {name: None for name in FEATURES}
    features["account_age_log"] = snap["features"].get("account_age_log")
    all_moves = [m for g in games for m in g["moves"]]
    eligible = [m for m in all_moves if m["eligible"]]
    times = np.array([m["seconds"] for m in eligible])
    if games:
        ratings = np.array([g["rating"] for g in games])
        day_span = max(1, (games[-1]["ended_at"] - games[0]["ended_at"]) / 86400 + 1)
        streak = best = 0
        for g in games:
            streak = streak + 1 if g["score"] == 1 else 0
            best = max(streak, best)
        features.update(
            rating=float(ratings[-1]),
            rating_gain=float(ratings[-1] - ratings[0]),
            rating_slope=finite(np.polyfit(np.arange(len(games)), ratings, 1)[0]) if len(games) > 1 else None,
            rating_volatility=finite(np.std(np.diff(ratings))) if len(games) > 1 else None,
            result_residual=mean([g["score"] - g["expected_score"] for g in games]),
            win_rate=mean([g["score"] == 1 for g in games]),
            longest_win_streak=best,
            games_per_day=len(games) / day_span,
            active_day_fraction=len({int(g["ended_at"] // 86400) for g in games}) / day_span,
            opponent_repeat_share=1 - len({g["opponent"].lower() for g in games}) / len(games),
        )
    if len(times):
        counts, _ = np.histogram(times, bins=[0, 1, 2, 4, 8, 16, 32, 64, np.inf])
        probabilities = counts[counts > 0] / len(times)
        logs = np.log1p(times)
        features.update(
            median_seconds=median(times),
            time_iqr_ratio=finite(
                (np.percentile(times, 75) - np.percentile(times, 25)) / max(1, np.median(times))
            ),
            log_time_mad=median(abs(logs - np.median(logs))),
            time_entropy=finite(-np.sum(probabilities * np.log2(probabilities))),
            band_5_8_share=mean((times >= 5) & (times <= 8)),
            time_branch_correlation=corr(logs, [m["branching"] for m in eligible]),
        )
    if all_moves:
        features.update(
            near_zero_share=mean([m["seconds"] <= 1 for m in all_moves]),
            scramble_share=mean([m["clock_fraction"] <= 0.1 for m in all_moves]),
            forced_median=median([m["seconds"] for m in all_moves if m["forced"]]),
            recapture_median=median([m["seconds"] for m in all_moves if m["recapture"]]),
        )
    ac = []
    for g in games:
        ts = [math.log1p(m["seconds"]) for m in g["moves"] if m["eligible"]]
        value = corr(ts[:-1], ts[1:])
        if value is not None:
            ac.append(value)
    features["time_autocorrelation"] = mean(ac)
    medians = [g["median_seconds"] for g in games if g["median_seconds"] is not None]
    features["game_median_spread"] = finite(np.std(medians)) if medians else None
    trajectory = account_trajectory(games)
    features.update(trajectory)
    total = sum(g["total_moves"] for g in games)
    prior = snap["coverage"]
    snap["features"] = features
    snap["trajectory_candidates"] = trajectory
    snap["coverage"] = {
        "games": len(games),
        "clock_games": sum(bool(g["moves"]) for g in games),
        "valid_clock_moves": len(all_moves),
        "eligible_clock_moves": len(eligible),
        "clock_fraction": len(all_moves) / total if total else 0,
        "excluded_games": prior.get("excluded_games", 0),
        "invalid_clocks": sum(g["invalid_clocks"] for g in games),
    }
    return snap

from __future__ import annotations

import io
import math
import re
from datetime import UTC, datetime

import chess
import chess.pgn
import numpy as np

FEATURE_VERSION = "engine-sequence-v3"
RESULTS = {"1-0", "0-1", "1/2-1/2"}
POOLS = {"rapid", "blitz"}
TIME_BINS = [0, 1, 2, 4, 8, 16, 32, 64, np.inf]
LOOKBACK_DAYS = (90, 180, 365, 730, None)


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


def snapshot(history, pool="rapid", cutoff=None, max_games=50):
    profile = history["profile"]
    username = profile["username"].lower()
    now = datetime.now(UTC).timestamp()
    cutoff = min(float(cutoff or now), now)
    candidates = [
        g
        for g in history["games"]
        if g.get("time_class") == pool
        and g.get("rules") == "chess"
        and g.get("rated")
        and 0 < g.get("end_time", 0) < cutoff
    ]
    if candidates:
        cutoff = min(cutoff, math.floor(max(g["end_time"] for g in candidates) / 86400) * 86400)
    games = recent_games(candidates, username, cutoff, max_games)
    joined = profile.get("joined")
    age = math.log1p(max(0, (cutoff - joined) / 86400)) if joined else None
    return {
        "username": username,
        "account_id": str(profile.get("player_id", username)),
        "avatar": profile.get("avatar"),
        "title": profile.get("title"),
        "platform": history.get("platform", "chess.com"),
        "pool": pool,
        "feature_version": FEATURE_VERSION,
        "source_status": profile.get("status", "unknown"),
        "cross_pool": profile.get("pools"),
        "features": account_features(games, age),
        "games": games,
        "coverage": measured_coverage(games),
    }


def with_games(snap, games):
    age = snap["features"].get("account_age_log")
    return dict(snap, games=games, features=account_features(games, age), coverage=measured_coverage(games))


def score_eligibility(snap):
    coverage = snap["coverage"]
    return (
        coverage["games"] >= 15
        and coverage["clock_games"] >= 15
        and coverage["eligible_clock_moves"] >= 200
        and coverage["clock_fraction"] >= 0.7
    )

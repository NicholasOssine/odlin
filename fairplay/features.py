from __future__ import annotations

import io
from datetime import datetime, timezone

import chess
import chess.pgn
import numpy as np

FEATURE_VERSION = "quick-clock-v1"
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


def parse_game(raw, username):
    if raw.get("rules") != "chess" or not raw.get("rated") or raw.get("time_class") not in {"rapid", "blitz"}:
        return None
    import re

    control = re.fullmatch(r"(\d+)(?:\+(\d+))?", str(raw.get("time_control", "")))
    if not control or int(control[1]) <= 0:
        return None
    base, increment = int(control[1]), int(control[2] or 0)
    pgn = raw.get("pgn", "")
    if not isinstance(pgn, str) or len(pgn) > 200_000:
        return None
    declared_result = re.search(r'\[Result\s+"([^"]+)"\]', pgn)
    if not declared_result or declared_result[1] not in {"1-0", "0-1", "1/2-1/2"}:
        return None
    game = chess.pgn.read_game(io.StringIO(pgn))
    if (
        not game
        or game.errors
        or game.headers.get("Result") not in {"1-0", "0-1", "1/2-1/2"}
        or game.headers.get("SetUp") == "1"
    ):
        return None
    if game.headers.get("WhiteTitle") == "BOT" or game.headers.get("BlackTitle") == "BOT":
        return None
    side = next(
        (s for s in ["white", "black"] if raw.get(s, {}).get("username", "").lower() == username), None
    )
    if side is None:
        return None
    us, them = raw[side], raw["black" if side == "white" else "white"]
    rating_key = "WhiteElo" if side == "white" else "BlackElo"
    opponent_key = "BlackElo" if side == "white" else "WhiteElo"
    try:
        rating, opponent_rating = int(game.headers[rating_key]), int(game.headers[opponent_key])
        ended = float(raw["end_time"])
    except (KeyError, TypeError, ValueError):
        return None
    board = game.board()
    color = side == "white"
    previous = {True: None, False: None}
    moves, total, invalid = [], 0, 0
    previous_capture_to = None
    for ply, node in enumerate(game.mainline(), 1):
        if ply > 1000:
            return None
        mover, move = board.turn, node.move
        capture = board.is_capture(move)
        clock = node.clock()
        if mover == color:
            total += 1
            thinking = elapsed(previous[mover], clock, increment)
            if thinking is not None:
                branches = board.legal_moves.count()
                fraction = min(2.0, previous[mover] / base)
                material = sum(
                    len(board.pieces(piece, c)) * val
                    for piece, val in [(1, 1), (2, 3), (3, 3), (4, 5), (5, 9)]
                    for c in [True, False]
                )
                moves.append(
                    {
                        "ply": ply,
                        "seconds": thinking,
                        "branching": branches,
                        "capture": int(capture),
                        "check": int(board.is_check()),
                        "clock_fraction": fraction,
                        "base": base,
                        "increment": increment,
                        "material": material,
                        "rating": rating,
                        "forced": branches == 1,
                        "recapture": capture and move.to_square == previous_capture_to,
                        "eligible": ply > 16 and branches > 1 and previous[mover] > max(10, base * 0.1),
                    }
                )
            elif previous[mover] is not None:
                invalid += 1
        previous[mover] = clock
        previous_capture_to = move.to_square if capture else None
        board.push(move)
    result = game.headers["Result"]
    score = 0.5 if result == "1/2-1/2" else float((result == "1-0") == color)
    expected = 1 / (1 + 10 ** (max(-1500, min(1500, opponent_rating - rating)) / 400))
    return {
        "id": raw.get("uuid") or raw.get("url"),
        "url": raw.get("url", ""),
        "ended_at": ended,
        "date": datetime.fromtimestamp(ended, timezone.utc).isoformat(),
        "rating": rating,
        "opponent_rating": opponent_rating,
        "opponent": them["username"],
        "score": score,
        "expected_score": expected,
        "time_class": raw["time_class"],
        "time_control": f"{base}+{increment}",
        "moves": moves,
        "total_moves": total,
        "invalid_clocks": invalid,
        "median_seconds": median([m["seconds"] for m in moves if m["eligible"]]),
    }

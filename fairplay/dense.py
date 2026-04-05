from __future__ import annotations

import hashlib
import io
import re

import chess
import chess.pgn
import numpy as np

from .features import elapsed
from .storage import DATA, read_json

DENSE_POSITIONS = 32
OPENING_PLIES = 16


def cached_body(path, platform="chess.com", data_dir=DATA, params=""):
    key = hashlib.sha256(f"{platform}{path}?{params}".encode()).hexdigest()
    record = read_json(data_dir / "cache" / f"{key}.json")
    return record.get("body") if record else None


def cached_archives(username, platform="chess.com", data_dir=DATA):
    listing = cached_body(f"/player/{username}/games/archives", platform, data_dir) or {}
    paths = []
    for url in listing.get("archives", []):
        match = re.search(r"/pub(/player/[a-zA-Z0-9_-]+/games/\d{4}/\d{2})$", url)
        if match:
            paths.append(match.group(1))
    return sorted(paths, reverse=True)


def cached_games(username, platform="chess.com", data_dir=DATA):
    for path in cached_archives(username, platform, data_dir):
        body = cached_body(path, platform, data_dir)
        for raw in (body or {}).get("games", []):
            yield raw


def dense_positions(raw, username, limit=DENSE_POSITIONS):
    pgn = raw.get("pgn") or ""
    game = chess.pgn.read_game(io.StringIO(pgn))
    if not game:
        return []
    side = next(
        (
            colour
            for colour in ("white", "black")
            if str(raw.get(colour, {}).get("username", "")).lower() == username.lower()
        ),
        None,
    )
    if side is None:
        return []
    colour = side == "white"
    control = re.fullmatch(r"(\d+)(?:\+(\d+))?", str(raw.get("time_control", "")))
    if not control:
        return []
    base, increment = int(control[1]), int(control[2] or 0)
    try:
        rating = int(game.headers["WhiteElo" if colour else "BlackElo"])
    except (KeyError, TypeError, ValueError):
        rating = None
    board = game.board()
    previous = {True: None, False: None}
    positions = []
    for ply, node in enumerate(game.mainline(), 1):
        mover, move = board.turn, node.move
        clock = node.clock()
        if mover == colour:
            thinking = elapsed(previous[mover], clock, increment)
            branches = board.legal_moves.count()
            if (
                thinking is not None
                and ply > OPENING_PLIES
                and branches > 1
                and previous[mover]
                and previous[mover] > max(10, base * 0.1)
            ):
                positions.append(
                    {
                        "fen": board.fen(),
                        "move": move.uci(),
                        "ply": ply,
                        "seconds": thinking,
                        "branching": branches,
                        "clock_fraction": min(2.0, previous[mover] / base),
                        "material": sum(
                            len(board.pieces(piece, side)) * value
                            for piece, value in [(1, 1), (2, 3), (3, 3), (4, 5), (5, 9)]
                            for side in [True, False]
                        ),
                        "rating": rating,
                    }
                )
        previous[mover] = clock
        board.push(move)
    if len(positions) > limit:
        positions = [positions[index] for index in np.linspace(0, len(positions) - 1, limit, dtype=int)]
    return positions

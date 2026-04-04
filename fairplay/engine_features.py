from __future__ import annotations

import os
import shutil
from pathlib import Path

import chess
import chess.engine
import numpy as np

POSITIONS_PER_ACCOUNT = 64
ENGINE_NODES = 2500


def engine_path():
    return os.environ.get("FAIRPLAY_STOCKFISH") or shutil.which("stockfish")


def selected_positions(snap, limit=POSITIONS_PER_ACCOUNT):
    games = [game for game in snap.get("games", []) if game.get("engine_positions")]
    if not games:
        return []
    game_limit = min(len(games), max(1, limit // 4))
    chosen_games = (
        games
        if len(games) <= game_limit
        else [games[i] for i in np.linspace(0, len(games) - 1, game_limit, dtype=int)]
    )
    per_game = max(1, limit // len(chosen_games))
    selected = []
    for game in chosen_games:
        positions = game["engine_positions"]
        chosen = (
            positions
            if len(positions) <= per_game
            else [positions[i] for i in np.linspace(0, len(positions) - 1, per_game, dtype=int)]
        )
        selected.extend(dict(position, game_id=game.get("id")) for position in chosen)
    return selected[:limit]


def analyze_position(engine, position, nodes=ENGINE_NODES):
    board = chess.Board(position["fen"])
    move = chess.Move.from_uci(position["move"])
    if move not in board.legal_moves:
        return None
    limit = chess.engine.Limit(nodes=nodes)
    lines = engine.analyse(board, limit, multipv=3)
    if not isinstance(lines, list):
        lines = [lines]
    pov = board.turn
    scored = [(line["score"].pov(pov).score(mate_score=2000), line.get("pv", [None])[0]) for line in lines]
    scored = [(score, candidate) for score, candidate in scored if score is not None]
    if not scored:
        return None
    best_score, best_move = scored[0]
    rank = next((index + 1 for index, (_, candidate) in enumerate(scored) if candidate == move), None)
    if rank:
        played_score = scored[rank - 1][0]
    else:
        played = engine.analyse(board, limit, root_moves=[move])
        played_score = played["score"].pov(pov).score(mate_score=2000)
    if played_score is None:
        return None
    gap = max(0, best_score - scored[1][0]) if len(scored) > 1 else 0
    return {
        **{
            key: position[key]
            for key in ["ply", "seconds", "branching", "clock_fraction", "material", "rating"]
        },
        "game_id": position.get("game_id"),
        "top1": int(move == best_move),
        "top3": int(rank is not None),
        "cp_loss": min(1000, max(0, best_score - played_score)),
        "best_gap": min(1000, gap),
    }


def open_engine(path=None):
    executable = path or engine_path()
    if not executable or not Path(executable).exists():
        raise FileNotFoundError("Stockfish is unavailable. Set FAIRPLAY_STOCKFISH to its executable path.")
    engine = chess.engine.SimpleEngine.popen_uci(executable)
    threads = max(
        1, min(4, int(os.environ.get("FAIRPLAY_ENGINE_THREADS", max(1, (os.cpu_count() or 2) // 2))))
    )
    supported = engine.options
    options = {}
    if "Threads" in supported:
        options["Threads"] = threads
    if "Hash" in supported:
        options["Hash"] = 256
    if options:
        engine.configure(options)
    return engine

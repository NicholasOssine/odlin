from __future__ import annotations

import math
import os
import shutil
from pathlib import Path

import chess
import chess.engine
import numpy as np

from .features import ENGINE_FEATURES

POSITIONS_PER_ACCOUNT = 64
ENGINE_NODES = 2500
CONTEXT_ENGINE_FEATURES = ["engine_game_weighted_loss", "engine_game_weighted_clean"]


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


def _correlation(a, b):
    return float(np.corrcoef(a, b)[0, 1]) if len(a) >= 5 and np.std(a) > 1e-9 and np.std(b) > 1e-9 else None


def aggregate(rows):
    result = {name: None for name in ENGINE_FEATURES}
    if not rows:
        return result
    loss = np.array([row["cp_loss"] for row in rows], dtype=float)
    quality = -np.log1p(loss)
    time_values = np.log1p([row["seconds"] for row in rows])
    difficulty = np.array([math.log1p(row["branching"]) / (1 + row["best_gap"] / 50) for row in rows])
    top1 = np.array([row["top1"] for row in rows])
    streak = best = 0
    for value in top1:
        streak = streak + 1 if value else 0
        best = max(best, streak)

    def area(a, b):
        if len(a) < 2:
            return None
        a, b = np.asarray(a), np.asarray(b)
        a = (a - a.mean()) / max(a.std(), 1e-9)
        b = (b - b.mean()) / max(b.std(), 1e-9)
        return float(np.mean(a[:-1] * b[1:] - b[:-1] * a[1:]))

    result.update(
        engine_top1_share=float(top1.mean()),
        engine_top3_share=float(np.mean([row["top3"] for row in rows])),
        engine_mean_cp_loss=float(loss.mean()),
        engine_median_cp_loss=float(np.median(loss)),
        engine_clean_share=float(np.mean(loss <= 10)),
        engine_only_move_match=float(np.mean([row["top1"] for row in rows if row["best_gap"] >= 80]))
        if any(row["best_gap"] >= 80 for row in rows)
        else None,
        engine_quality_time_correlation=_correlation(quality, time_values),
        engine_quality_branch_correlation=_correlation(quality, difficulty),
        engine_top1_streak=float(best),
        engine_quality_difficulty_area=area(quality, difficulty),
        engine_quality_time_area=area(quality, time_values),
    )
    game_losses = {}
    for row in rows:
        game_losses.setdefault(row.get("game_id"), []).append(row["cp_loss"])
    per_game_clean = sorted(
        (float(np.mean(np.asarray(values) <= 10)) for values in game_losses.values()), reverse=True
    )
    per_game_median = np.asarray([np.median(values) for values in game_losses.values()], dtype=float)
    result.update(
        engine_top3_game_clean_share=float(np.mean(per_game_clean[:3])),
        engine_low_loss_game_share=float(np.mean(per_game_median <= 10)),
        engine_game_quality_spread=float(np.std(np.log1p(per_game_median))),
    )
    by_game = {}
    for row in rows:
        if row.get("game_id") and row.get("clock_fraction") is not None and row.get("branching", 0) > 1:
            gap_weight = min(1.0, max(0.0, row["best_gap"] / 100))
            clock_weight = min(1.0, max(0.0, row["clock_fraction"] * 5))
            by_game.setdefault(row["game_id"], []).append((row["cp_loss"], gap_weight * clock_weight))
    game_metrics = []
    for pairs in by_game.values():
        losses, weights = np.asarray(pairs, dtype=float).T
        if weights.sum() >= 1:
            game_metrics.append(
                (np.average(np.log1p(losses), weights=weights), np.average(losses <= 10, weights=weights))
            )
    if len(game_metrics) >= 5:
        result.update(zip(CONTEXT_ENGINE_FEATURES, np.mean(game_metrics, axis=0).tolist()))
    return result


def analyze_snapshot(snap, engine, nodes=ENGINE_NODES):
    rows = []
    for position in selected_positions(snap):
        try:
            row = analyze_position(engine, position, nodes)
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError, ValueError, KeyError):
            row = None
        if row:
            rows.append(row)
    return {"account_id": snap["account_id"], "positions": rows, "features": aggregate(rows)}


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

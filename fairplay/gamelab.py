from __future__ import annotations

import io
import os
import re
import shutil
import time
from urllib.parse import urlparse

import chess
import chess.engine
import chess.pgn

from .chesscom import ChessCom, SourceError
from .lichess import Lichess
from .storage import DATA, read_json

ENGINE_PLIES = 60
ENGINE_BUDGET = 25.0
ENGINE_DEPTH = 12


def platform_of(url: str) -> str:
    host = urlparse(url.strip()).netloc.lower() if "://" in url else ""
    if host in {"lichess.org", "www.lichess.org"}:
        return "lichess"
    if host in {"www.chess.com", "chess.com"}:
        return "chess.com"
    if re.fullmatch(r"[a-zA-Z0-9]{8}([a-zA-Z0-9]{4})?", url.strip()):
        return "lichess"
    raise ValueError("Paste a lichess.org or chess.com game URL.")


def chesscom_id(url: str) -> str:
    parsed = urlparse(url.strip())
    match = re.fullmatch(r"/(?:game|live|analysis(?:/game)?)/(?:live|daily)/(\d+)/?", parsed.path)
    if not match:
        raise ValueError("Use a Chess.com game URL, for example https://www.chess.com/game/live/123456789.")
    return match.group(1)


def remembered_player(identity, data_dir):
    jobs = sorted((data_dir / "jobs").glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in jobs[:40]:
        report = (read_json(path) or {}).get("report") or {}
        if report.get("platform") != "chess.com":
            continue
        for game in report.get("games", []):
            if str(game.get("url", "")).rstrip("/").endswith(identity):
                return report.get("username")
    return None


def load_game(url: str, username=None, data_dir=DATA):
    platform = platform_of(url)
    if platform == "lichess":
        with Lichess(data_dir) as source:
            return platform, source.game(url), source.observations.copy()
    identity = chesscom_id(url)
    username = username or remembered_player(identity, data_dir)
    if not username:
        raise SourceError(
            "Chess.com publishes games only inside a player's monthly archive. Add either player's username above.",
            "username_required",
        )
    with ChessCom(data_dir) as source:
        history = source.history(username)
        for raw in history["games"]:
            if str(raw.get("url", "")).rstrip("/").endswith(identity):
                return platform, raw, source.observations.copy()
    raise SourceError("That game is not in the player's last three monthly archives.", "not_found")


def engine_path():
    return os.environ.get("FAIRPLAY_STOCKFISH") or shutil.which("stockfish")


def engine_review(raw, username, path=None, plies=ENGINE_PLIES, budget=ENGINE_BUDGET):
    path = path or engine_path()
    if not path:
        return {"available": False, "reason": "No UCI engine configured. Set FAIRPLAY_STOCKFISH to enable."}
    game = chess.pgn.read_game(io.StringIO(raw.get("pgn", "")))
    if not game:
        return {"available": False, "reason": "The game could not be replayed."}
    colour = chess.WHITE if raw.get("white", {}).get("username", "").lower() == username else chess.BLACK
    started, reviewed, results = time.monotonic(), 0, []
    try:
        with chess.engine.SimpleEngine.popen_uci(path) as engine:
            name = engine.id.get("name", "engine")
            limit = chess.engine.Limit(depth=ENGINE_DEPTH)
            board = game.board()
            for node in game.mainline():
                move = node.move
                if board.turn == colour and reviewed < plies and time.monotonic() - started < budget:
                    best = engine.analyse(board, limit)
                    top = best.get("pv", [None])[0]
                    score = best["score"].pov(colour).score(mate_score=2000)
                    if move == top:
                        loss = 0
                    else:
                        played = engine.analyse(board, limit, root_moves=[move])
                        loss = max(0, score - played["score"].pov(colour).score(mate_score=2000))
                    results.append({"ply": board.ply() + 1, "match": move == top, "loss": int(loss)})
                    reviewed += 1
                board.push(move)
    except (chess.engine.EngineError, chess.engine.EngineTerminatedError, OSError) as exc:
        return {"available": False, "reason": f"The engine could not be used: {exc}"}
    if not results:
        return {"available": False, "reason": "No positions were reviewed."}
    losses = [r["loss"] for r in results]
    return {
        "available": True,
        "engine": name,
        "depth": ENGINE_DEPTH,
        "reviewed": len(results),
        "complete": reviewed >= sum(1 for _ in results) and time.monotonic() - started < budget,
        "match_rate": sum(r["match"] for r in results) / len(results),
        "mean_loss": sum(losses) / len(losses),
        "clean_share": sum(1 for value in losses if value <= 10) / len(losses),
        "moves": results,
    }

from __future__ import annotations

import hashlib
import html
import io
import math
import os
import re
import shutil
import statistics
import time
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlparse

import chess
import chess.engine
import chess.pgn
import httpx

from .chesscom import ChessCom, SourceError
from .features import game_eligibility, game_features, move_rows, parse_game
from .gamemodel import model_summary, review_engine
from .lichess import Lichess
from .storage import ARTIFACTS, DATA, read_json, write_json

ARCHIVE_SEARCH_MONTHS = 36
ENGINE_PLIES = 500
ENGINE_BUDGET = 45.0
ENGINE_DEPTH = 10


def normalize_game_reference(value: str) -> str:
    text = value.strip()
    chesscom = re.search(r"(?is)(?:www\.)?chess\.com\b.{0,280}?\b(\d{5,20})\b", text)
    if chesscom:
        return f"https://www.chess.com/game/live/{chesscom.group(1)}"
    lichess = re.search(
        r"(?i)(?:www\.)?lichess\.org/(?:analysis/(?:standard/)?)?([a-z0-9]{8})(?:[a-z0-9]{4})?", text
    )
    if lichess:
        return f"https://lichess.org/{lichess.group(1)}"
    if re.fullmatch(r"[a-zA-Z0-9]{8}(?:[a-zA-Z0-9]{4})?", text):
        return f"https://lichess.org/{text[:8]}"
    raise ValueError("Paste a Chess.com or Lichess game link.")


def platform_of(url: str) -> str:
    normalized = normalize_game_reference(url)
    host = urlparse(normalized).netloc.lower()
    if host in {"lichess.org", "www.lichess.org"}:
        return "lichess"
    if host in {"www.chess.com", "chess.com"}:
        return "chess.com"
    raise ValueError("Paste a lichess.org or chess.com game URL.")


def chesscom_id(url: str) -> str:
    parsed = urlparse(normalize_game_reference(url))
    match = re.fullmatch(r"/game/live/(\d{5,20})", parsed.path)
    if not match:
        raise ValueError("Use a Chess.com game URL, for example https://www.chess.com/game/live/123456789.")
    return match.group(1)


def chesscom_game_metadata(identity: str, data_dir=DATA):
    cache = data_dir / "game-pages" / f"{identity}.json"
    stored = read_json(cache)
    if stored and time.time() - stored.get("fetched_at", 0) < 86400:
        return stored
    callback = f"https://www.chess.com/callback/live/game/{identity}"
    headers = {"User-Agent": "FairplayLab/0.1 (public game analysis)", "Accept": "application/json"}
    try:
        response = httpx.get(callback, timeout=12, follow_redirects=False, headers=headers)
        if response.status_code == 200 and len(response.content) <= 1_000_000:
            payload = response.json()
            game = payload.get("game") or {}
            headers_data = game.get("pgnHeaders") or {}
            players = [str(headers_data.get(colour, "")).lower() for colour in ("White", "Black")]
            players = [name for name in players if re.fullmatch(r"[a-zA-Z0-9_-]{2,50}", name)]
            date = str(headers_data.get("Date", ""))
            month = date[:7].replace(".", "/") if re.fullmatch(r"\d{4}\.\d{2}\.\d{2}", date) else None
            if len(players) == 2:
                record = {"players": players, "month": month, "fetched_at": time.time()}
                write_json(cache, record)
                return record
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        pass
    target = f"https://www.chess.com/game/live/{identity}"
    try:
        response = httpx.get(
            target,
            timeout=12,
            follow_redirects=False,
            headers={"User-Agent": "FairplayLab/0.1 (local public-history research)", "Accept": "text/html"},
        )
        if response.status_code != 200 or len(response.content) > 1_000_000:
            return []
        title = html.unescape(
            (re.search(r"<title[^>]*>(.*?)</title>", response.text, re.I | re.S) or [None, ""])[1]
        )
        match = re.search(
            r"Chess:\s*([a-zA-Z0-9_-]{2,50})\s+vs\s+([a-zA-Z0-9_-]{2,50})\s*-\s*Chess\.com", title, re.I
        )
        players = [match.group(1).lower(), match.group(2).lower()] if match else []
        record = {
            "url_sha256": hashlib.sha256(target.encode()).hexdigest(),
            "players": players,
            "month": None,
            "fetched_at": time.time(),
        }
        if players:
            write_json(cache, record)
        return record
    except httpx.HTTPError:
        return {"players": [], "month": None}


def chesscom_players(identity: str, data_dir=DATA):
    return chesscom_game_metadata(identity, data_dir).get("players", [])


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
    url = normalize_game_reference(url)
    platform = platform_of(url)
    if platform == "lichess":
        with Lichess(data_dir) as source:
            return platform, source.game(url), source.observations.copy()
    identity = chesscom_id(url)
    metadata = chesscom_game_metadata(identity, data_dir)
    candidates = [
        name
        for name in [remembered_player(identity, data_dir), *metadata.get("players", []), username]
        if name
    ]
    candidates = list(dict.fromkeys(candidates))
    if not candidates:
        raise SourceError(
            "That public Chess.com game could not be found. Check the game ID and try again.", "not_found"
        )
    with ChessCom(data_dir) as source:
        for candidate in candidates:
            if metadata.get("month"):
                path = f"/player/{candidate}/games/{metadata['month']}"
                try:
                    for raw in source.get(path, ttl=7 * 86400).get("games", []):
                        if str(raw.get("url", "")).rstrip("/").endswith(identity):
                            return platform, raw, source.observations.copy()
                except SourceError as exc:
                    if exc.code != "not_found":
                        raise
            raw = source.find_game(candidate, identity, months=ARCHIVE_SEARCH_MONTHS)
            if raw:
                return platform, raw, source.observations.copy()
    raise SourceError(
        f"That game is not in the inferred players' public archives from the last {ARCHIVE_SEARCH_MONTHS} months.",
        "not_found",
    )


def engine_path():
    return os.environ.get("FAIRPLAY_STOCKFISH") or shutil.which("stockfish")


def clear_gap_threshold(rating):
    return max(80, min(260, 260 - (max(800, min(2300, rating)) - 800) * 0.12))


def captured_value(board, move):
    if board.is_en_passant(move):
        return 1
    piece = board.piece_at(move.to_square)
    return (
        {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}.get(
            piece.piece_type, 0
        )
        if piece
        else 0
    )


def clear_choice_reason(board, best_move, best_gap, best_mate, rating, legal_moves):
    if legal_moves == 1:
        return "only legal move"
    mate_limit = 1 if rating < 1200 else 2 if rating < 1600 else 3 if rating < 2000 else 4
    if best_mate is not None and 0 < best_mate <= mate_limit:
        return f"mate in {best_mate}"
    threshold = clear_gap_threshold(rating)
    if best_gap is not None and best_gap >= threshold:
        return "one move preserves the evaluation"
    if best_gap is not None and best_gap >= threshold * 0.6 and captured_value(board, best_move) >= 3:
        return "clearly winning capture"
    return None


def pressure_profile(game):
    rating = game.get("rating") or 1600
    learned = (
        read_json(ARTIFACTS / "time-pressure-thresholds.json")
        or read_json(Path(__file__).with_name("time-pressure-thresholds.json"))
        or {}
    )
    bands = (learned.get("pools") or {}).get(game.get("time_class"), [])
    band = next(
        (row for row in bands if row.get("min_rating", 0) <= rating <= row.get("max_rating", 9999)), None
    )
    if not band:
        return {
            "available": False,
            "moves": 0,
            "median_seconds": None,
            "normal_median_seconds": None,
            "pace_ratio": None,
        }
    threshold = float(band["threshold_seconds"])
    base = next((move.get("base") for move in game.get("moves", []) if move.get("base")), threshold * 2)
    threshold = min(threshold, base * 0.6)
    moves = [
        move
        for move in game.get("moves", [])
        if move.get("ply", 0) > 16 and not move.get("forced") and move.get("clock_before") is not None
    ]
    pressured = [move["seconds"] for move in moves if move["clock_before"] <= threshold]
    normal = [move["seconds"] for move in moves if move["clock_before"] > threshold]
    normal_median = statistics.median(normal) if normal else None
    pressure_median = statistics.median(pressured) if pressured else None
    ratio = pressure_median / max(0.5, normal_median) if len(pressured) >= 2 and len(normal) >= 3 else None
    return {
        "available": ratio is not None,
        "threshold_seconds": round(threshold),
        "moves": len(pressured),
        "median_seconds": pressure_median,
        "normal_median_seconds": normal_median,
        "pace_ratio": ratio,
        "rating_band": [band["min_rating"], band["max_rating"]],
        "reference_moves": band.get("moves"),
    }


def timing_summary(game):
    times = [
        move["seconds"]
        for move in game.get("moves", [])
        if move.get("eligible") and move.get("seconds") is not None
    ]
    if not times:
        return {"median_seconds": None, "usual_low_seconds": None, "usual_high_seconds": None}
    ordered = sorted(times)
    return {
        "median_seconds": statistics.median(ordered),
        "usual_low_seconds": ordered[max(0, round((len(ordered) - 1) * 0.25))],
        "usual_high_seconds": ordered[min(len(ordered) - 1, round((len(ordered) - 1) * 0.75))],
        "middle_spread_seconds": ordered[min(len(ordered) - 1, round((len(ordered) - 1) * 0.75))]
        - ordered[max(0, round((len(ordered) - 1) * 0.25))],
    }


def board_positions(raw):
    game = chess.pgn.read_game(io.StringIO(raw.get("pgn", "")))
    if not game:
        return []
    board = game.board()
    positions = [{"ply": 0, "fen": board.fen(), "san": "Start"}]
    for node in game.mainline():
        if len(positions) > 1000:
            break
        san = board.san(node.move)
        board.push(node.move)
        positions.append({"ply": board.ply(), "fen": board.fen(), "san": san})
    return positions


def engine_review(raw, username, game=None, path=None, plies=ENGINE_PLIES, budget=ENGINE_BUDGET, handle=None):
    path = path or engine_path()
    if not path and handle is None:
        return {"available": False, "reason": "No UCI engine configured. Set FAIRPLAY_STOCKFISH to enable."}
    pgn_game = chess.pgn.read_game(io.StringIO(raw.get("pgn", "")))
    if not pgn_game:
        return {"available": False, "reason": "The game could not be replayed."}
    parsed = game or parse_game(raw, username)
    timings = {
        move["ply"]: move for move in (parsed or {}).get("display_moves", (parsed or {}).get("moves", []))
    }
    colour = chess.WHITE if raw.get("white", {}).get("username", "").lower() == username else chess.BLACK
    rating = int((parsed or {}).get("rating") or 1600)
    started, reviewed, results = time.monotonic(), 0, []
    expected_moves = min(plies, int((parsed or {}).get("total_moves") or plies))
    try:
        with (
            nullcontext(handle) if handle is not None else chess.engine.SimpleEngine.popen_uci(path) as engine
        ):
            name = engine.id.get("name", "engine")
            limit = chess.engine.Limit(depth=ENGINE_DEPTH)
            board = pgn_game.board()
            for node in pgn_game.mainline():
                move = node.move
                ply = board.ply() + 1
                if board.turn == colour and reviewed < plies and time.monotonic() - started < budget:
                    lines = engine.analyse(board, limit, multipv=min(5, board.legal_moves.count()))
                    lines = lines if isinstance(lines, list) else [lines]
                    candidates = [(line["score"].pov(colour), line.get("pv", [None])[0]) for line in lines]
                    candidates = [
                        (score, candidate)
                        for score, candidate in candidates
                        if candidate is not None and score.score(mate_score=2000) is not None
                    ]
                    if not candidates:
                        board.push(move)
                        continue
                    best_score, top = candidates[0]
                    rank = next(
                        (index + 1 for index, (_, candidate) in enumerate(candidates) if candidate == move),
                        None,
                    )
                    if rank:
                        played_score = candidates[rank - 1][0].score(mate_score=2000)
                    else:
                        played = engine.analyse(board, limit, root_moves=[move])
                        played_score = played["score"].pov(colour).score(mate_score=2000)
                    numeric_best = best_score.score(mate_score=2000)
                    loss = max(0, numeric_best - played_score) if played_score is not None else 2000
                    second = candidates[1][0].score(mate_score=2000) if len(candidates) > 1 else None
                    best_gap = max(0, numeric_best - second) if second is not None else None
                    best_mate = best_score.mate()
                    reason = clear_choice_reason(
                        board, top, best_gap, best_mate, rating, board.legal_moves.count()
                    )
                    timing = timings.get(ply, {})
                    results.append(
                        {
                            "ply": ply,
                            "rank": rank,
                            "match": move == top,
                            "top3": bool(rank and rank <= 3),
                            "top5": bool(rank and rank <= 5),
                            "loss": int(min(2000, loss)),
                            "best_gap": int(best_gap) if best_gap is not None else None,
                            "clear_choice": bool(reason),
                            "clear_reason": reason,
                            "seconds": timing.get("seconds"),
                            "san": timing.get("san"),
                            "capture_value": captured_value(board, move),
                        }
                    )
                    reviewed += 1
                board.push(move)
    except (chess.engine.EngineError, chess.engine.EngineTerminatedError, OSError) as exc:
        return {"available": False, "reason": f"The engine could not be used: {exc}"}
    if not results:
        return {"available": False, "reason": "No positions were reviewed."}
    losses = [r["loss"] for r in results]
    clear_times = [
        row["seconds"] for row in results if row["clear_choice"] and row.get("seconds") is not None
    ]
    other_times = [
        row["seconds"] for row in results if not row["clear_choice"] and row.get("seconds") is not None
    ]
    streak = longest = 0
    for row in results:
        streak = streak + 1 if row["top3"] else 0
        longest = max(longest, streak)
    return {
        "available": True,
        "engine": name,
        "depth": ENGINE_DEPTH,
        "reviewed": len(results),
        "complete": reviewed >= expected_moves and time.monotonic() - started < budget,
        "match_rate": sum(r["match"] for r in results) / len(results),
        "top3_rate": sum(r["top3"] for r in results) / len(results),
        "top5_rate": sum(r["top5"] for r in results) / len(results),
        "mean_loss": sum(losses) / len(losses),
        "average_centipawn_loss": sum(losses) / len(losses),
        "estimated_accuracy": sum(100 * math.exp(-value / 200) for value in losses) / len(losses),
        "median_loss": statistics.median(losses),
        "clean_share": sum(1 for value in losses if value <= 10) / len(losses),
        "inaccuracies": sum(1 for value in losses if 50 <= value < 100),
        "mistakes": sum(1 for value in losses if 100 <= value < 200),
        "blunders": sum(1 for value in losses if value >= 200),
        "longest_top3_streak": longest,
        "clear_choice_count": len(clear_times),
        "clear_choice_median_seconds": statistics.median(clear_times) if clear_times else None,
        "clear_choice_gap": statistics.median(other_times) - statistics.median(clear_times)
        if clear_times and other_times
        else None,
        "clear_gap_threshold": round(clear_gap_threshold(rating)),
        "moves": results,
    }


def analyze_side(raw, username, scorer=None, handle=None, review=False):
    game = parse_game(raw, username)
    if not game:
        return None
    side = {
        "username": username,
        "rating": game["rating"],
        "opponent": game["opponent"],
        "opponent_rating": game["opponent_rating"],
        "score": game["score"],
        "expected_score": game["expected_score"],
        "time_control": game["time_control"],
        "median_seconds": game["median_seconds"],
        "moves": move_rows(game),
        "features": game_features(game),
        "timing_summary": timing_summary(game),
        "time_pressure": pressure_profile(game),
        "timed_moves": sum(m["eligible"] for m in game["moves"]),
        "eligible": game_eligibility(game),
        "scoring": scorer.score(game, handle)
        if scorer
        else {
            "score": None,
            "state": "model_not_trained" if game_eligibility(game) else "insufficient_data",
            "model_version": None,
            "reference_count": 0,
            "contributions": [],
        },
    }
    side["engine"] = engine_review(raw, username, game=game, handle=handle) if review else None
    return side


def build_game_report(raw, platform, scorer=None, engine=False, viewer=None):
    names = {colour: str(raw.get(colour, {}).get("username", "")) for colour in ("white", "black")}
    if not names["white"] or not names["black"]:
        raise SourceError("This game is missing player names.", "unsupported_game")
    pool = raw.get("time_class")
    sides = {}
    handle = review_engine() if (scorer or engine) else None
    try:
        for colour, name in names.items():
            side = analyze_side(raw, name.lower(), scorer=scorer, handle=handle, review=engine)
            if side:
                side["colour"] = colour
                sides[colour] = side
    finally:
        if handle is not None:
            handle.quit()
    if not sides:
        raise SourceError("This game could not be replayed with clock data.", "unsupported_game")
    ranked = sorted(
        sides.values(),
        key=lambda s: (s["scoring"]["score"] is not None, s["scoring"]["score"] or 0, s["timed_moves"]),
        reverse=True,
    )
    viewer_colour = next(
        (colour for colour, name in names.items() if viewer and name.lower() == viewer.lower()), None
    )
    selected = ("black" if viewer_colour == "white" else "white") if viewer_colour else ranked[0]["colour"]
    return {
        "platform": platform,
        "url": raw.get("url", ""),
        "id": str(raw.get("uuid") or raw.get("url", "")),
        "pool": pool,
        "time_control": next(iter(sides.values()))["time_control"],
        "end_time": raw.get("end_time"),
        "players": {
            colour: {"username": names[colour], "rating": (sides.get(colour) or {}).get("rating")}
            for colour in names
        },
        "positions": board_positions(raw),
        "sides": sides,
        "selected": selected,
        "engine_available": bool(engine_path()),
        "model": model_summary(scorer),
        "generated_at": time.time(),
        "limitations": [
            "One game is a small sample: a single unusual game is common in ordinary play.",
            "Move times are reconstructed from published clocks, not measured directly.",
            "Without engine review, only positions with one legal move are marked forced. Engine-reviewed clear choices use rating-adjusted evaluation gaps, short mates and clearly winning captures.",
            "Games inherit their account's public status during training, so the model learns what games from flagged accounts look like, not which game was assisted.",
        ],
    }

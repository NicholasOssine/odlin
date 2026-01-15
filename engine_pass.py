from __future__ import annotations

import io
import random
import shutil

import chess
import chess.engine
import chess.pgn
import config
import numpy as np
import store

ENGINE_DIR = config.FEATURES_DIR / "engine"
MATCH_MODEL_PATH = config.MODEL_DIR / "match_expectation.joblib"
MATCH_FEATURES = ["own_rating", "gap", "legal_count", "phase", "material_np", "clk_frac"]

EN_KEYS = [
    "en_match_rate",
    "en_mean_z",
    "en_game_z_p95",
    "en_frac_game_z2",
    "en_acpl_med",
    "en_acpl_q90",
    "en_gap_med",
    "en_n_pos",
]


def find_stockfish():
    return config.STOCKFISH_PATH or shutil.which("stockfish")


def _cp(info, turn):
    s = info.get("score")
    if s is None:
        return None
    return float(np.clip(s.pov(turn).score(mate_score=1500), -1500, 1500))


def sample_positions(username: str):
    u = username.lower()
    rng = random.Random(hash(u) & 0xFFFF)
    metas = []
    seen = set()
    for month in store.load_stored_months(u):
        for g in month.get("games", []):
            if not store.roughly_usable(g):
                continue
            uid = g.get("uuid") or g.get("url")
            if uid in seen:
                continue
            seen.add(uid)
            metas.append(g)
    metas.sort(key=lambda g: g.get("end_time") or 0)
    metas = metas[-config.ENGINE_MAX_GAMES :]

    out = []
    for g in metas:
        w = (g.get("white") or {}).get("username", "").lower()
        i_am_white = w == u
        me = g["white"] if i_am_white else g["black"]
        my_color = chess.WHITE if i_am_white else chess.BLACK
        try:
            game = chess.pgn.read_game(io.StringIO(g["pgn"]))
        except Exception:
            continue
        if game is None:
            continue
        board = game.board()
        cands = []
        ply = 0
        base, _ = (None, None)
        try:
            from timeparse import parse_time_control

            base, _ = parse_time_control(g.get("time_control", ""))
        except Exception:
            pass
        for node in game.mainline():
            mv = node.move
            if mv is None:
                break
            ply += 1
            if board.turn == my_color and ply > 16:
                legal = board.legal_moves.count()
                if legal >= 6:
                    clk = node.clock()
                    npm = sum(
                        {chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}.get(p.piece_type, 0)
                        for p in board.piece_map().values()
                        if p.piece_type != chess.PAWN
                    )
                    cands.append(
                        {
                            "game_uid": g.get("uuid") or g.get("url"),
                            "fen": board.fen(),
                            "played": mv.uci(),
                            "ply": ply,
                            "legal_count": legal,
                            "phase": 2 if npm <= 12 else 1,
                            "material_np": npm,
                            "clk_frac": (clk / base) if (clk is not None and base) else np.nan,
                            "own_rating": me.get("rating"),
                        }
                    )
            try:
                board.push(mv)
            except Exception:
                break
        if cands:
            out += rng.sample(cands, min(config.ENGINE_POSITIONS_PER_GAME, len(cands)))
    return out

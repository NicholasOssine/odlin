from __future__ import annotations

import io

import chess
import chess.pgn

PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
DRAW_CODES = {"agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient"}
LOSS_TIMEOUT = {"timeout", "abandoned"}


def parse_time_control(tc: str):
    if not tc or "/" in tc:
        return None, None
    try:
        if "+" in tc:
            base, inc = tc.split("+", 1)
            return float(base), float(inc)
        return float(tc), 0.0
    except ValueError:
        return None, None


def _score_from_code(code: str) -> float:
    if code == "win":
        return 1.0
    if code in DRAW_CODES:
        return 0.5
    return 0.0


def _material_nonpawn(board) -> int:
    return sum(
        PIECE_VALUES.get(p.piece_type, 0) for p in board.piece_map().values() if p.piece_type != chess.PAWN
    )


def _material_total(board) -> int:
    return sum(PIECE_VALUES.get(p.piece_type, 0) for p in board.piece_map().values())


def parse_game(g: dict, username: str):
    u = username.lower()
    w = g.get("white", {}) or {}
    b = g.get("black", {}) or {}
    if (w.get("username") or "").lower() == u:
        i_am_white = True
    elif (b.get("username") or "").lower() == u:
        i_am_white = False
    else:
        return None

    base, inc = parse_time_control(g.get("time_control", ""))
    if base is None or base <= 0:
        return None

    try:
        game = chess.pgn.read_game(io.StringIO(g["pgn"]))
    except Exception:
        return None
    if game is None:
        return None

    me, opp = (w, b) if i_am_white else (b, w)
    my_code = me.get("result", "")
    meta = {
        "game_uid": g.get("uuid") or g.get("url") or "",
        "end_time": int(g.get("end_time") or 0),
        "time_class": g.get("time_class", ""),
        "base": base,
        "inc": inc,
        "white": i_am_white,
        "own_rating": me.get("rating"),
        "opp_rating": opp.get("rating"),
        "opp_username": (opp.get("username") or "").lower(),
        "score": _score_from_code(my_code),
        "my_code": my_code,
        "opp_code": opp.get("result", ""),
    }

    board = game.board()
    my_color = chess.WHITE if i_am_white else chess.BLACK
    prev_clock = {chess.WHITE: None, chess.BLACK: None}
    last_capture_sq = None
    rows = []
    n_plies = 0
    n_own = 0
    n_own_clock = 0

    for node in game.mainline():
        move = node.move
        if move is None:
            break
        mover = board.turn
        n_plies += 1
        is_own = mover == my_color
        clk = node.clock()

        if is_own:
            n_own += 1
            spent = None
            if clk is not None:
                ref = prev_clock[mover] if prev_clock[mover] is not None else base
                spent = ref - clk + inc
                if spent < 0:
                    spent = 0.0
                if spent > base * 1.5:
                    spent = None
                else:
                    n_own_clock += 1
            if spent is not None:
                legal = board.legal_moves.count()
                is_cap = board.is_capture(move)
                rows.append(
                    {
                        "game_uid": meta["game_uid"],
                        "ply": n_plies,
                        "spent": round(spent, 2),
                        "clk_frac": round(min(max(clk / base, 0.0), 1.5), 4),
                        "legal_count": legal,
                        "is_only": int(legal == 1),
                        "in_check": int(board.is_check()),
                        "is_capture": int(is_cap),
                        "is_recapture": int(
                            bool(is_cap and last_capture_sq is not None and move.to_square == last_capture_sq)
                        ),
                        "gives_check": int(board.gives_check(move)),
                        "material": _material_total(board),
                        "material_np": _material_nonpawn(board),
                        "phase": (0 if n_plies <= 16 else (2 if _material_nonpawn(board) <= 12 else 1)),
                        "premove": int(spent <= 0.15),
                        "base": base,
                        "inc": inc,
                        "time_class": meta["time_class"],
                        "own_rating": meta["own_rating"],
                    }
                )
        if clk is not None:
            prev_clock[mover] = clk
        last_capture_sq = move.to_square if board.is_capture(move) else None
        try:
            board.push(move)
        except Exception:
            return None

    if n_plies < 12 or n_own < 6:
        return None

    meta["n_plies"] = n_plies
    meta["n_own_moves"] = n_own
    meta["has_clocks"] = int(n_own_clock >= max(4, 0.8 * n_own))
    if not meta["has_clocks"]:
        rows = []
    return meta, rows

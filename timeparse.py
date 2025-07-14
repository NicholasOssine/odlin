from __future__ import annotations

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

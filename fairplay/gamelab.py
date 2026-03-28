from __future__ import annotations

import re
from urllib.parse import urlparse

from .chesscom import ChessCom, SourceError
from .lichess import Lichess
from .storage import DATA, read_json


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

from __future__ import annotations

import re
from urllib.parse import urlparse

from .chesscom import PublicSource, SourceError

BASE = "https://lichess.org"
POOLS = {"blitz", "rapid"}


def normalize_username(value: str) -> str:
    value = value.strip()
    if "://" in value:
        parsed = urlparse(value)
        if parsed.scheme != "https" or parsed.netloc.lower() not in {"lichess.org", "www.lichess.org"}:
            raise ValueError("Use a Lichess username or an HTTPS profile URL.")
        match = re.fullmatch(r"/@/([a-zA-Z0-9_-]{2,30})/?", parsed.path)
        if not match:
            raise ValueError("Use a Lichess profile URL, for example https://lichess.org/@/name.")
        value = match.group(1)
    if not re.fullmatch(r"[a-zA-Z0-9_-]{2,30}", value):
        raise ValueError("Lichess usernames contain 2–30 letters, numbers, hyphens or underscores.")
    return value.lower()


def game_id(value: str) -> str:
    value = value.strip()
    if "://" in value:
        parsed = urlparse(value)
        if parsed.scheme != "https" or parsed.netloc.lower() not in {"lichess.org", "www.lichess.org"}:
            raise ValueError("Use an HTTPS lichess.org game URL.")
        match = re.match(r"/([a-zA-Z0-9]{8})(?:[a-zA-Z0-9]{4})?(?:/(?:white|black))?/?$", parsed.path)
        if not match:
            raise ValueError("Use a Lichess game URL, for example https://lichess.org/abcd1234.")
        return match.group(1)
    if not re.fullmatch(r"[a-zA-Z0-9]{8}([a-zA-Z0-9]{4})?", value):
        raise ValueError("A Lichess game id is eight characters.")
    return value[:8]


def as_common(raw, fallback_speed=None):
    speed = raw.get("speed") or fallback_speed
    if raw.get("variant") != "standard" or speed not in POOLS:
        return None
    players = raw.get("players") or {}
    sides = {}
    for colour in ("white", "black"):
        side = players.get(colour) or {}
        user = side.get("user") or {}
        name = user.get("name") or user.get("id")
        if not name:
            return None
        sides[colour] = {"username": name, "rating": side.get("rating")}
    clock = raw.get("clock") or {}
    initial, increment = clock.get("initial"), clock.get("increment")
    if initial is None or increment is None:
        return None
    identity = raw.get("id")
    ended = raw.get("lastMoveAt") or raw.get("createdAt")
    if not identity or not ended:
        return None
    return {
        "uuid": identity,
        "url": f"{BASE}/{identity}",
        "rated": bool(raw.get("rated")),
        "rules": "chess",
        "time_class": speed,
        "time_control": f"{int(initial)}+{int(increment)}",
        "end_time": float(ended) / 1000,
        "white": sides["white"],
        "black": sides["black"],
        "pgn": raw.get("pgn") or "",
    }


class Lichess(PublicSource):
    base = BASE
    platform = "lichess"

    def profile(self, username, refresh=False):
        raw = self.get(f"/api/user/{username}", refresh=refresh)
        if raw.get("closed") and not raw.get("tosViolation"):
            status = "closed"
        elif raw.get("tosViolation"):
            status = "closed:fair_play_violations"
        else:
            status = "basic"
        return {
            "username": raw.get("username") or username,
            "player_id": raw.get("id") or username,
            "joined": (raw.get("createdAt") or 0) / 1000 or None,
            "status": status,
            "title": raw.get("title"),
        }

    def history(self, username: str, months=3, refresh=False, target_pool=None, target_games=50):
        username = normalize_username(username)
        profile = self.profile(username, refresh=refresh)
        params = {
            "max": str(min(300, (target_games + 30) * 2)),
            "rated": "true",
            "perfType": target_pool or "blitz,rapid",
            "clocks": "true",
            "pgnInJson": "true",
            "sort": "dateDesc",
        }
        exported = self.get(
            f"/api/games/user/{username}", params=params, ttl=3600, refresh=refresh, lines=True
        )
        games = [common for common in (as_common(raw) for raw in exported) if common]
        return {
            "platform": self.platform,
            "profile": profile,
            "games": games,
            "observations": self.observations.copy(),
            "archives_requested": 1,
        }

    def game(self, identity: str, refresh=False):
        raw = self.get(
            f"/game/export/{game_id(identity)}",
            params={"clocks": "true", "evals": "false", "pgnInJson": "true"},
            ttl=7 * 86400,
            refresh=refresh,
        )
        common = as_common(raw)
        if not common:
            raise SourceError(
                "Only rated standard blitz and rapid games with clocks can be analyzed.", "unsupported_game"
            )
        return common

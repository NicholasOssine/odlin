from __future__ import annotations

import re
from urllib.parse import urlparse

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

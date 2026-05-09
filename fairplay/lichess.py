from __future__ import annotations

import re
from urllib.parse import urlparse

from .source import PublicSource

BASE = "https://lichess.org"
POOLS = ("blitz", "rapid")
RESULTS = {"white": "1-0", "black": "0-1"}
DRAWN = {"draw", "stalemate"}
SPARE_GAMES = 40
EXPORT = {"rated": "true", "clocks": "true", "sort": "dateDesc"}
BERSERK_SHARE = 0.75


def normalize_username(value: str) -> str:
    value = value.strip()
    if "://" in value:
        parsed = urlparse(value)
        if parsed.scheme != "https" or parsed.netloc.lower() not in {"lichess.org", "www.lichess.org"}:
            raise ValueError("Use a Lichess username or an HTTPS profile URL.")
        match = re.fullmatch(r"/@/([a-zA-Z0-9_-]{2,30})/?", parsed.path)
        if not match:
            raise ValueError("Use a Lichess profile URL, for example https://lichess.org/@/name.")
        value = match[1]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{2,30}", value):
        raise ValueError("Lichess usernames contain 2–30 letters, numbers, hyphens or underscores.")
    return value.lower()


def clock_comment(centiseconds):
    hours, rest = divmod(max(0, int(centiseconds)), 360_000)
    minutes, rest = divmod(rest, 6_000)
    seconds, hundredths = divmod(rest, 100)
    return f"{{ [%clk {hours}:{minutes:02d}:{seconds:02d}.{hundredths:02d}] }}"


def movetext(sans, clocks, result):
    parts = []
    for index, san in enumerate(sans):
        if index % 2 == 0:
            parts.append(f"{index // 2 + 1}.")
        parts += [san, clock_comment(clocks[index])]
    return " ".join([*parts, result])


def read_sides(raw):
    sides = {}
    for colour in ("white", "black"):
        side = (raw.get("players") or {}).get(colour) or {}
        user = side.get("user") or {}
        name = user.get("name") or user.get("id")
        if not name or side.get("rating") is None or user.get("title") == "BOT":
            return None
        sides[colour] = {"username": name, "rating": int(side["rating"])}
    return sides


def as_common(raw):
    if raw.get("variant") != "standard" or raw.get("speed") not in POOLS or raw.get("initialFen"):
        return None
    result = RESULTS.get(raw.get("winner")) or ("1/2-1/2" if raw.get("status") in DRAWN else None)
    sides = read_sides(raw)
    clock = raw.get("clock") or {}
    initial, increment = clock.get("initial"), clock.get("increment")
    identity, ended = raw.get("id"), raw.get("lastMoveAt") or raw.get("createdAt")
    if not result or not sides or not identity or not ended or initial is None or increment is None:
        return None
    sans, clocks = (raw.get("moves") or "").split(), raw.get("clocks") or []
    if len(sans) < 2 or len(clocks) < len(sans) or min(clocks[:2]) < initial * BERSERK_SHARE * 100:
        return None
    url = f"{BASE}/{identity}"
    headers = [f'[Site "{url}"]', f'[Result "{result}"]']
    headers += [f'[{colour.capitalize()}Elo "{side["rating"]}"]' for colour, side in sides.items()]
    return {
        "uuid": identity,
        "url": url,
        "rated": bool(raw.get("rated")),
        "rules": "chess",
        "time_class": raw["speed"],
        "time_control": f"{int(initial)}+{int(increment)}",
        "end_time": float(ended) / 1000,
        **sides,
        "pgn": "\n".join(headers) + "\n\n" + movetext(sans, clocks, result),
    }


def account_status(raw):
    if raw.get("tosViolation"):
        return "closed:fair_play_violations"
    return "closed" if raw.get("closed") else "basic"


def as_profile(raw, fallback=""):
    name = raw.get("id") or raw.get("username") or fallback
    perfs = raw.get("perfs") or {}
    entries = {pool: perfs.get(pool) or {} for pool in POOLS}
    return {
        "username": raw.get("username") or name,
        "player_id": name,
        "joined": (raw.get("createdAt") or 0) / 1000 or None,
        "status": account_status(raw),
        "title": raw.get("title"),
        "pools": {
            pool: {"rating": e.get("rating"), "games": e.get("games") or 0} for pool, e in entries.items()
        },
    }


class Lichess(PublicSource):
    base = BASE
    platform = "lichess"

    def profile(self, username):
        return as_profile(self.get(f"/api/user/{username}"), username)

    def profiles(self, usernames, ttl=6 * 3600):
        found = {}
        for raw in self.get("/api/users", body=",".join(usernames), ttl=ttl) or []:
            profile = as_profile(raw)
            if profile["player_id"]:
                found[profile["player_id"].lower()] = profile
        return found

    def history(self, username, months=None, target_pool=None, target_games=50, ttl=6 * 3600, profile=None):
        username = normalize_username(username)
        profile = profile or self.profile(username)
        games = []
        for pool in [target_pool] if target_pool else POOLS:
            params = dict(EXPORT, perfType=pool, max=str(min(300, target_games + SPARE_GAMES)))
            exported = self.get(f"/api/games/user/{username}", params=params, ttl=ttl, lines=True)
            common = [game for game in map(as_common, exported) if game]
            games += [game for game in common if game["time_class"] == pool]
        return {"platform": self.platform, "profile": profile, "games": games}

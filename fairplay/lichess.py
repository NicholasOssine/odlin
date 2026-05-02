from __future__ import annotations

import re
from urllib.parse import urlparse

from .chesscom import SourceError
from .source import PublicSource

BASE = "https://lichess.org"
POOLS = {"blitz", "rapid"}
RESULTS = {"white": "1-0", "black": "0-1"}
DRAWN = {"draw", "stalemate"}
BULK_ACCOUNTS = 300
EXPORT = {"max": "60", "rated": "true", "clocks": "true", "sort": "dateDesc"}
BOTH_POOLS = "blitz,rapid"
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


def as_common(raw, fallback_speed=None):
    speed = raw.get("speed") or fallback_speed
    if raw.get("variant") != "standard" or speed not in POOLS or raw.get("initialFen"):
        return None
    result = RESULTS.get(raw.get("winner")) or ("1/2-1/2" if raw.get("status") in DRAWN else None)
    if not result:
        return None
    players = raw.get("players") or {}
    sides, headers = {}, []
    for colour in ("white", "black"):
        side = players.get(colour) or {}
        user = side.get("user") or {}
        name, rating = user.get("name") or user.get("id"), side.get("rating")
        if not name or rating is None or user.get("title") == "BOT":
            return None
        sides[colour] = {"username": name, "rating": rating}
        headers.append(f'[{colour.capitalize()}Elo "{int(rating)}"]')
    clock = raw.get("clock") or {}
    initial, increment = clock.get("initial"), clock.get("increment")
    if initial is None or increment is None:
        return None
    identity = raw.get("id")
    ended = raw.get("lastMoveAt") or raw.get("createdAt")
    if not identity or not ended:
        return None
    sans = (raw.get("moves") or "").split()
    clocks = raw.get("clocks") or []
    if len(sans) < 2 or len(clocks) < len(sans):
        return None
    if any(clocks[index] < initial * BERSERK_SHARE * 100 for index in (0, 1)):
        return None
    headers = [f'[Site "{BASE}/{identity}"]', f'[Result "{result}"]', *headers]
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
        "pgn": "\n".join(headers) + "\n\n" + movetext(sans, clocks, result),
    }


def as_profile(raw, fallback=""):
    name = raw.get("id") or raw.get("username") or fallback
    return {
        "username": raw.get("username") or name,
        "player_id": name,
        "joined": (raw.get("createdAt") or 0) / 1000 or None,
        "status": "closed:fair_play_violations"
        if raw.get("tosViolation")
        else "closed"
        if raw.get("closed")
        else "basic",
        "title": raw.get("title"),
    }


class Lichess(PublicSource):
    base = BASE
    platform = "lichess"

    def profile(self, username, refresh=False):
        return as_profile(self.get(f"/api/user/{username}", refresh=refresh), username)

    def statuses(self, usernames, refresh=False, ttl=6 * 3600):
        found = {}
        batch = sorted({normalize_username(name) for name in usernames})
        for start in range(0, len(batch), BULK_ACCOUNTS):
            chunk = batch[start : start + BULK_ACCOUNTS]
            for raw in self.get("/api/users", body=",".join(chunk), ttl=ttl, refresh=refresh) or []:
                name = (raw.get("id") or raw.get("username") or "").lower()
                if not name:
                    continue
                perfs = raw.get("perfs") or {}
                found[name] = dict(
                    as_profile(raw, name),
                    seen_at=(raw.get("seenAt") or 0) / 1000 or None,
                    ratings={pool: (perfs.get(pool) or {}).get("rating") for pool in POOLS},
                    pool_games={pool: (perfs.get(pool) or {}).get("games") or 0 for pool in POOLS},
                )
        return found

    def history(
        self,
        username: str,
        months=3,
        refresh=False,
        target_pool=None,
        target_games=50,
        ttl=6 * 3600,
        profile=None,
    ):
        username = normalize_username(username)
        profile = profile or self.profile(username, refresh=refresh)
        wanted = str(min(300, target_games + 10))
        exported = []
        for pool in [target_pool] if target_pool else sorted(POOLS):
            exported += self.get(
                f"/api/games/user/{username}",
                params=dict(EXPORT, perfType=pool, max=wanted),
                ttl=ttl,
                refresh=refresh,
                lines=True,
            )
        games = [common for common in (as_common(raw) for raw in exported) if common]
        if target_pool:
            games = [game for game in games if game["time_class"] == target_pool]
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
            params={"clocks": "true", "evals": "false"},
            ttl=7 * 86400,
            refresh=refresh,
        )
        common = as_common(raw)
        if not common:
            raise SourceError(
                "Only rated standard blitz and rapid games with clocks can be analyzed.", "unsupported_game"
            )
        return common

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import urlparse

from .source import PublicSource, SourceError

POOLS = ("rapid", "blitz")
SPARE_GAMES = 30


def normalize_username(value: str) -> str:
    value = value.strip()
    if "://" in value:
        parsed = urlparse(value)
        if parsed.scheme != "https" or parsed.netloc.lower() not in {"www.chess.com", "chess.com"}:
            raise ValueError("Use a username or an HTTPS member profile URL.")
        match = re.fullmatch(r"/member/([a-zA-Z0-9_-]{2,50})/?", parsed.path)
        if not match:
            raise ValueError("Use a member profile URL.")
        value = match[1]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{2,50}", value):
        raise ValueError("Usernames must contain 2–50 letters, numbers, hyphens or underscores.")
    return value.lower()


def usable_games(games, pool):
    return sum(
        bool(g.get("rated")) and g.get("rules") == "chess" and g.get("time_class") == pool for g in games
    )


class ChessCom(PublicSource):
    base = "https://api.chess.com/pub"
    platform = "chess.com"
    interval = 0.15

    def profile(self, username):
        return self.get(f"/player/{username}")

    def profiles(self, usernames, ttl=86400):
        found = {}
        for username in usernames:
            try:
                found[username] = self.get(f"/player/{username}", ttl=ttl)
            except SourceError as exc:
                if exc.code != "not_found":
                    raise
        return found

    def archives(self, username):
        found = []
        for url in self.get(f"/player/{username}/games/archives").get("archives", []):
            parsed = urlparse(url)
            match = re.fullmatch(r"/pub/player/([a-zA-Z0-9_-]+)/games/(\d{4})/(\d{2})", parsed.path)
            if parsed.netloc == "api.chess.com" and match and match[1].lower() == username:
                found.append((f"{match[2]}/{match[3]}", parsed.path.removeprefix("/pub")))
        return sorted(found, reverse=True)

    def pools(self, username):
        try:
            stats = self.get(f"/player/{username}/stats")
        except (SourceError, TimeoutError):
            return {}
        found = {}
        for pool in POOLS:
            values = stats.get(f"chess_{pool}") or {}
            record = values.get("record") or {}
            found[pool] = {
                "rating": (values.get("last") or {}).get("rating"),
                "games": sum(record.get(key, 0) for key in ("win", "loss", "draw")),
            }
        return found

    def history(self, username, months=36, archive_months=None, target_pool=None, target_games=50):
        username = normalize_username(username)
        profile = self.profile(username)
        username = normalize_username(profile.get("username", username))
        available = [
            entry for entry in self.archives(username) if not archive_months or entry[0] in archive_months
        ]
        this_month = datetime.now(UTC).strftime("%Y/%m")
        wanted = [target_pool] if target_pool else POOLS
        games = []
        for month, path in available[:months]:
            games += self.get(path, ttl=3600 if month == this_month else 7 * 86400).get("games", [])
            if all(usable_games(games, pool) >= target_games + SPARE_GAMES for pool in wanted):
                break
        return {
            "platform": self.platform,
            "profile": dict(profile, pools=self.pools(username)),
            "games": games,
        }

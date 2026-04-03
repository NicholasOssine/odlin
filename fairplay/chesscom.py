from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlparse

import httpx

from .storage import DATA, process_lock, read_json, write_json

NETWORK_LOCKS = {}
BASE = "https://api.chess.com/pub"


def request_interval(platform="chess.com"):
    try:
        default = "1.0" if platform == "lichess" else ".15"
        variable = (
            "FAIRPLAY_LICHESS_REQUEST_INTERVAL" if platform == "lichess" else "FAIRPLAY_REQUEST_INTERVAL"
        )
        return min(5.0, max(0.0, float(os.environ.get(variable, default))))
    except ValueError:
        return 1.0 if platform == "lichess" else 0.15


FAMILIES = (
    ("/api/games/", "games"),
    ("/game/export/", "games"),
    ("/api/users", "accounts"),
    ("/api/user/", "accounts"),
)


def limit_family(path):
    return next((name for prefix, name in FAMILIES if path.startswith(prefix)), "default")


class SourceError(Exception):
    def __init__(self, message, code="upstream_unavailable"):
        super().__init__(message)
        self.code = code


def normalize_username(value: str, hosts=("www.chess.com", "chess.com")) -> str:
    value = value.strip()
    if "://" in value:
        parsed = urlparse(value)
        if parsed.scheme != "https" or parsed.netloc.lower() not in hosts:
            raise ValueError("Use a username or an HTTPS member profile URL.")
        match = re.fullmatch(r"/(?:member|@)/([a-zA-Z0-9_-]{2,50})/?", parsed.path)
        if not match:
            raise ValueError("Use a member profile URL.")
        value = match.group(1)
    if not re.fullmatch(r"[a-zA-Z0-9_-]{2,50}", value):
        raise ValueError("Usernames must contain 2–50 letters, numbers, hyphens or underscores.")
    return value.lower()


class PublicSource:
    base = BASE
    platform = "chess.com"
    lock_timeout = 30

    def __init__(self, data_dir: Path = DATA, transport=None):
        self.data_dir = data_dir
        self.transport = transport
        self.observations = []
        self.client = httpx.Client(timeout=20, follow_redirects=False, transport=transport)

    def close(self):
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def get(self, path: str, ttl=86400, refresh=False, params=None, lines=False, body=None):
        if not re.fullmatch(r"/[a-zA-Z0-9_/.-]+", path) or ".." in path:
            raise ValueError("Invalid public API path")
        query = urlencode(sorted((params or {}).items()))
        key = hashlib.sha256(f"{self.platform}{path}?{query}#{body or ''}".encode()).hexdigest()
        cache = self.data_dir / "cache" / f"{key}.json"
        cached = read_json(cache)
        if cached and not refresh and time.time() - cached["fetched_at"] < ttl:
            self.observations.append({"path": path, "fetched_at": cached["fetched_at"], "cached": True})
            return cached["body"]
        early = (
            read_json(self.data_dir / "network-state.json", {}).get(self.platform, {}).get("last_request", 0)
            + request_interval(self.platform)
            - time.time()
        )
        if early > 0:
            time.sleep(early)
        with (
            NETWORK_LOCKS.setdefault(self.platform, threading.Lock()),
            process_lock(self.data_dir / f"network-{self.platform}.lock", timeout=self.lock_timeout),
        ):
            cached = read_json(cache)
            now = time.time()
            if cached and not refresh and now - cached["fetched_at"] < ttl:
                self.observations.append({"path": path, "fetched_at": cached["fetched_at"], "cached": True})
                return cached["body"]
            family = limit_family(path)
            schedule = read_json(self.data_dir / "network-state.json", {}).get(self.platform, {})
            if (schedule.get("cooldowns", {}).get(family) or schedule.get("cooldown_until", 0)) > now:
                raise SourceError(
                    "The platform requested a pause. Try again after the cooldown.", "rate_limited"
                )
            time.sleep(max(0, schedule.get("last_request", 0) + request_interval(self.platform) - now))
            headers = {
                "User-Agent": os.environ.get(
                    "FAIRPLAY_USER_AGENT", "FairplayLab/0.1 (local public-history research)"
                ),
                "Accept": "application/x-ndjson" if lines else "application/json",
            }
            if cached:
                if cached.get("etag"):
                    headers["If-None-Match"] = cached["etag"]
                if cached.get("last_modified"):
                    headers["If-Modified-Since"] = cached["last_modified"]
            url = self.base + path + (f"?{query}" if query else "")
            try:
                with self.client.stream(
                    "POST" if body is not None else "GET",
                    url,
                    headers=headers,
                    content=body.encode() if body is not None else None,
                ) as response:
                    if response.status_code == 429:
                        delay = (
                            max(60, int(response.headers.get("Retry-After", "60")))
                            if response.headers.get("Retry-After", "60").isdigit()
                            else 60
                        )
                        state = read_json(self.data_dir / "network-state.json", {})
                        state.setdefault(self.platform, {}).setdefault("cooldowns", {})[family] = (
                            time.time() + delay
                        )
                        write_json(self.data_dir / "network-state.json", state)
                        raise SourceError(
                            "The platform rate limited this request. Collection is resumable.", "rate_limited"
                        )
                    if response.status_code in {404, 410}:
                        raise SourceError("This public account or archive is unavailable.", "not_found")
                    if response.status_code == 304 and cached:
                        record = dict(cached, fetched_at=time.time())
                    else:
                        if response.status_code != 200:
                            raise SourceError(f"The platform returned HTTP {response.status_code}.")
                        size, chunks = 0, []
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > 25_000_000:
                                raise SourceError(
                                    "Response exceeds the 25 MB local request budget.", "budget_exceeded"
                                )
                            chunks.append(chunk)
                        raw = b"".join(chunks)
                        parsed = (
                            [json.loads(line) for line in raw.splitlines() if line.strip()]
                            if lines
                            else json.loads(raw)
                        )
                        record = {
                            "path": path,
                            "fetched_at": time.time(),
                            "etag": response.headers.get("etag"),
                            "last_modified": response.headers.get("last-modified"),
                            "body": parsed,
                        }
            except (httpx.HTTPError, ValueError) as exc:
                raise SourceError("Unable to read the platform's public data. Try again later.") from exc
            finally:
                state = read_json(self.data_dir / "network-state.json", {})
                state.setdefault(self.platform, {})["last_request"] = time.time()
                write_json(self.data_dir / "network-state.json", state)
            write_json(cache, record)
            write_json(self.data_dir / "observations" / key / f"{time.time_ns()}.json", record)
            self.observations.append({"path": path, "fetched_at": record["fetched_at"], "cached": False})
            return record["body"]


class ChessCom(PublicSource):
    def archives(self, username, refresh=False, canonical=None):
        canonical = canonical or normalize_username(
            self.get(f"/player/{username}", refresh=refresh).get("username", username)
        )
        found = []
        for url in self.get(f"/player/{canonical}/games/archives").get("archives", []):
            parsed = urlparse(url)
            expected = re.fullmatch(r"/pub/player/([a-zA-Z0-9_-]+)/games/(\d{4})/(\d{2})", parsed.path)
            if parsed.netloc == "api.chess.com" and expected and expected[1].lower() == canonical:
                found.append((f"{expected[2]}/{expected[3]}", parsed.path.removeprefix("/pub")))
        return sorted(found, reverse=True)

    def find_game(self, username, identity, months=36):
        username = normalize_username(username)
        for month, path in self.archives(username)[:months]:
            current = datetime.now(timezone.utc).strftime("%Y/%m")
            for raw in self.get(path, ttl=3600 if month == current else 7 * 86400).get("games", []):
                if str(raw.get("url", "")).rstrip("/").endswith(identity):
                    return raw
        return None

    def history(
        self, username: str, months=3, archive_months=None, refresh=False, target_pool=None, target_games=50
    ):
        username = normalize_username(username)
        profile = self.get(f"/player/{username}", refresh=refresh)
        canonical = normalize_username(profile.get("username", username))
        available = self.archives(username, canonical=canonical)
        selected = [entry for entry in available if archive_months is None or entry[0] in archive_months][
            :months
        ]
        games = []
        archives_requested = 0
        for month, path in selected:
            current = datetime.now(timezone.utc).strftime("%Y/%m")
            games.extend(self.get(path, ttl=3600 if month == current else 7 * 86400).get("games", []))
            archives_requested += 1
            candidate_pools = [target_pool] if target_pool else ["rapid", "blitz"]
            usable = {
                candidate_pool: sum(
                    g.get("rated") and g.get("rules") == "chess" and g.get("time_class") == candidate_pool
                    for g in games
                )
                for candidate_pool in candidate_pools
            }
            if all(count >= target_games + 30 for count in usable.values()):
                break
        return {
            "platform": self.platform,
            "profile": profile,
            "games": games,
            "observations": self.observations.copy(),
            "archives_requested": archives_requested,
        }

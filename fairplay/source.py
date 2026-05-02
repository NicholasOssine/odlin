from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from . import storage
from .storage import process_lock, read_json, write_json

USER_AGENT = "Odlin/1.0 (public-history research)"
NETWORK_LOCKS = {}
MAX_BYTES = 25_000_000
FAMILIES = (("/api/games/", "games"), ("/api/user", "accounts"))


class SourceError(Exception):
    def __init__(self, message, code="upstream_unavailable"):
        super().__init__(message)
        self.code = code


def limit_family(path):
    return next((name for prefix, name in FAMILIES if path.startswith(prefix)), "default")


def retry_delay(response):
    value = response.headers.get("Retry-After", "")
    return max(60, int(value)) if value.isdigit() else 60


def parse_body(raw, lines):
    if lines:
        return [json.loads(line) for line in raw.splitlines() if line.strip()]
    return json.loads(raw)


class PublicSource:
    base = ""
    platform = ""
    interval = 1.0
    lock_timeout = 30

    def __init__(self, data_dir: Path | None = None):
        self.data_dir = data_dir or storage.DATA
        self.client = httpx.Client(timeout=20, follow_redirects=False)

    def close(self):
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def network(self):
        return read_json(self.data_dir / "network-state.json", {}).get(self.platform, {})

    def update_network(self, change):
        path = self.data_dir / "network-state.json"
        state = read_json(path, {})
        change(state.setdefault(self.platform, {}))
        write_json(path, state)

    def wait_turn(self):
        time.sleep(max(0, self.network().get("last_request", 0) + self.interval - time.time()))

    def get(self, path: str, ttl=86400, params=None, lines=False, body=None):
        if not re.fullmatch(r"/[a-zA-Z0-9_/.-]+", path) or ".." in path:
            raise ValueError("Invalid public API path")
        query = urlencode(sorted((params or {}).items()))
        key = hashlib.sha256(f"{self.platform}{path}?{query}#{body or ''}".encode()).hexdigest()
        cache = self.data_dir / "cache" / f"{key}.json"
        cached = read_json(cache)
        if cached and time.time() - cached["fetched_at"] < ttl:
            return cached["body"]
        self.wait_turn()
        thread_lock = NETWORK_LOCKS.setdefault(self.platform, threading.Lock())
        lock_path = self.data_dir / f"network-{self.platform}.lock"
        with thread_lock, process_lock(lock_path, timeout=self.lock_timeout):
            cached = read_json(cache)
            if cached and time.time() - cached["fetched_at"] < ttl:
                return cached["body"]
            family = limit_family(path)
            if self.network().get("cooldowns", {}).get(family, 0) > time.time():
                raise SourceError(
                    "The platform requested a pause. Try again after the cooldown.", "rate_limited"
                )
            self.wait_turn()
            record = self.fetch(path + (f"?{query}" if query else ""), family, cached, lines, body)
            write_json(cache, record)
            return record["body"]

    def fetch(self, address, family, cached, lines, body):
        headers = {
            "User-Agent": os.environ.get("FAIRPLAY_USER_AGENT", USER_AGENT),
            "Accept": "application/x-ndjson" if lines else "application/json",
        }
        if cached and cached.get("etag"):
            headers["If-None-Match"] = cached["etag"]
        if cached and cached.get("last_modified"):
            headers["If-Modified-Since"] = cached["last_modified"]
        method = "GET" if body is None else "POST"
        content = None if body is None else body.encode()
        try:
            with self.client.stream(
                method, self.base + address, headers=headers, content=content
            ) as response:
                return self.read(response, family, cached, lines)
        except (httpx.HTTPError, ValueError) as exc:
            raise SourceError("Unable to read the platform's public data. Try again later.") from exc
        finally:
            self.update_network(lambda state: state.update(last_request=time.time()))

    def read(self, response, family, cached, lines):
        if response.status_code == 429:
            until = time.time() + retry_delay(response)
            self.update_network(lambda state: state.setdefault("cooldowns", {}).update({family: until}))
            raise SourceError("The platform rate limited this request. Try again shortly.", "rate_limited")
        if response.status_code in {404, 410}:
            raise SourceError("This public account or archive is unavailable.", "not_found")
        if response.status_code == 304 and cached:
            return dict(cached, fetched_at=time.time())
        if response.status_code != 200:
            raise SourceError(f"The platform returned HTTP {response.status_code}.")
        raw = bytearray()
        for chunk in response.iter_bytes():
            raw += chunk
            if len(raw) > MAX_BYTES:
                raise SourceError("The platform's response is too large.", "budget_exceeded")
        return {
            "fetched_at": time.time(),
            "etag": response.headers.get("etag"),
            "last_modified": response.headers.get("last-modified"),
            "body": parse_body(bytes(raw), lines),
        }

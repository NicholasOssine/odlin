from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

from . import storage
from .storage import read_json, write_json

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

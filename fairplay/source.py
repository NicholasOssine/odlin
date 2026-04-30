from __future__ import annotations

import json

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

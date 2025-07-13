from __future__ import annotations

import hashlib
import json
import time

import config
import requests

BASE = "https://api.chess.com/pub"
CACHE_DIR = config.DATA_DIR / "cache" / "http"

_session = requests.Session()
_session.headers["User-Agent"] = config.USER_AGENT
_last_request_at = 0.0


class OfflineError(RuntimeError):
    pass


def _cache_path(url: str):
    h = hashlib.sha1(url.encode()).hexdigest()[:16]
    tail = url.replace(BASE + "/", "").replace("/", "_").replace("?", "_")[:80]
    return CACHE_DIR / f"{tail}.{h}.json"


def get_json(url: str, use_cache: bool = True):
    global _last_request_at
    cp = _cache_path(url)
    if use_cache and cp.exists():
        try:
            obj = json.loads(cp.read_text())
            return None if obj == {"__404__": True} else obj
        except json.JSONDecodeError:
            cp.unlink(missing_ok=True)
    if config.OFFLINE:
        raise OfflineError(f"offline mode, and {url} is not in the cache")

    for attempt in range(config.MAX_RETRIES + 1):
        wait = config.REQUEST_INTERVAL_S - (time.time() - _last_request_at)
        if wait > 0:
            time.sleep(wait)
        _last_request_at = time.time()
        try:
            r = _session.get(url, timeout=config.TIMEOUT_S)
        except requests.RequestException:
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 200:
            try:
                obj = r.json()
            except json.JSONDecodeError:
                time.sleep(5 * (attempt + 1))
                continue
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(json.dumps(obj))
            return obj
        if r.status_code == 404:
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(json.dumps({"__404__": True}))
            return None
        if r.status_code == 429:
            time.sleep(config.BACKOFF_429_S * (attempt + 1))
            continue
        if 500 <= r.status_code < 600:
            time.sleep(10 * (attempt + 1))
            continue
        return None
    return None


def profile(username):
    return get_json(f"{BASE}/player/{username.lower()}")


def stats(username):
    return get_json(f"{BASE}/player/{username.lower()}/stats")


def archives(username):
    return get_json(f"{BASE}/player/{username.lower()}/games/archives")


def month(username, yyyy: int, mm: int, use_cache: bool = True):
    return get_json(f"{BASE}/player/{username.lower()}/games/{yyyy}/{mm:02d}", use_cache=use_cache)


def titled(title):
    return get_json(f"{BASE}/titled/{title}")


def country_players(cc):
    return get_json(f"{BASE}/country/{cc}/players")

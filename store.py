from __future__ import annotations

import json
import re
from pathlib import Path

import chesscom
import config

_MONTH_RE = re.compile(r"/games/(\d{4})/(\d{2})/?$")


def player_dir(u: str) -> Path:
    return config.DATA_DIR / "players" / u.lower()


def _load(p: Path):
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except json.JSONDecodeError:
        return None


def _save(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj))


def get_profile(u, fetch=True):
    p = player_dir(u) / "profile.json"
    obj = _load(p)
    if obj is None and fetch:
        obj = chesscom.profile(u)
        if obj is not None:
            _save(p, obj)
    return obj


def get_stats(u, fetch=True):
    p = player_dir(u) / "stats.json"
    obj = _load(p)
    if obj is None and fetch:
        obj = chesscom.stats(u)
        if obj is not None:
            _save(p, obj)
    return obj


def get_archive_list(u, fetch=True):
    p = player_dir(u) / "archives.json"
    obj = _load(p)
    if obj is None and fetch:
        obj = chesscom.archives(u)
        if obj is not None:
            _save(p, obj)
    return obj


def month_key(url: str):
    m = _MONTH_RE.search(url)
    return (int(m.group(1)), int(m.group(2))) if m else None


def get_month(u, yyyy: int, mm: int, fetch=True, refresh=False):
    p = player_dir(u) / "archives" / f"{yyyy}-{mm:02d}.json"
    obj = None if refresh else _load(p)
    if obj is None and fetch:
        obj = chesscom.month(u, yyyy, mm, use_cache=not refresh)
        if obj is not None:
            _save(p, obj)
    return obj


def stored_month_files(u):
    d = player_dir(u) / "archives"
    return sorted(d.glob("*.json")) if d.exists() else []


def load_stored_months(u):
    out = []
    for f in stored_month_files(u):
        obj = _load(f)
        if obj and obj.get("games"):
            out.append(obj)
    return out


def roughly_usable(g: dict) -> bool:
    return (
        g.get("rules") == config.RULES
        and g.get("time_class") in config.TIME_CLASSES
        and (bool(g.get("rated")) or not config.RATED_ONLY)
        and bool(g.get("pgn"))
    )


def download_recent_games(
    u, max_games=config.MAX_GAMES_PER_PLAYER, max_months=config.MAX_ARCHIVE_MONTHS, refresh_latest=False
):
    arts = get_archive_list(u)
    if not arts or not arts.get("archives"):
        return 0, 0, "no_archive_list"
    urls = [x for x in arts["archives"] if month_key(x)][-max_months:][::-1]
    n_games, n_months = 0, 0
    for i, url in enumerate(urls):
        yyyy, mm = month_key(url)
        m = get_month(u, yyyy, mm, refresh=(refresh_latest and i == 0))
        n_months += 1
        if m and m.get("games"):
            n_games += sum(1 for g in m["games"] if roughly_usable(g))
        if n_games >= max_games:
            break
    return n_months, n_games, ("ok" if n_games else "empty_archives")

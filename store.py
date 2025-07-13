from __future__ import annotations

import json
from pathlib import Path

import chesscom
import config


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

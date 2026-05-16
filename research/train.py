from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

from fairplay.accountmodel import feature_row
from fairplay.features import score_eligibility, with_games
from fairplay.ml import (
    label,
)
from fairplay.storage import read_json


def looks_manipulated(snap):
    losses = [game for game in snap["games"] if game["score"] == 0]
    short = sum(game["total_moves"] <= 10 for game in losses) / max(1, len(losses))
    repeated = snap["features"].get("opponent_repeat_share") or 0
    return short >= 0.2 or (repeated >= 0.5 and len(losses) >= 10)


def game_ids(path):
    snap = read_json(path)
    return snap["account_id"], [game["id"] for game in snap["games"]]


def shared_games(paths, executor):
    owners = defaultdict(set)
    for account, ids in executor.map(game_ids, paths, chunksize=20):
        for identity in ids:
            owners[identity].add(account)
    return {identity for identity, accounts in owners.items() if len(accounts) > 1}


def load_row(path, shared):
    snap = read_json(path)
    target = label(snap["source_status"])
    snap = with_games(snap, [game for game in snap["games"] if game["id"] not in shared])
    if target is None or not score_eligibility(snap) or (target and looks_manipulated(snap)):
        return None
    return {
        "account_id": snap["account_id"],
        "label": target,
        "role": "titled" if snap["title"] else snap["cohort_role"],
        "features": feature_row(snap),
    }


def load_rows(folder):
    paths = sorted(folder.glob("*.json"))
    with ProcessPoolExecutor() as executor:
        shared = shared_games(paths, executor)
        rows = executor.map(load_row, paths, [shared] * len(paths), chunksize=20)
        return [row for row in rows if row]

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from fairplay.accountmodel import INPUTS, feature_row
from fairplay.features import score_eligibility, with_games
from fairplay.ml import (
    REFERENCE_COVERAGE,
    band,
    label,
)
from fairplay.storage import read_json

MINIMUM_VALIDATED_BANDS = 4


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


def ratings(rows):
    return [row["features"]["rating"] for row in rows]


def labels(rows):
    return np.array([row["label"] for row in rows], dtype=int)


def group_by_band(rows, values):
    grouped = defaultdict(list)
    for rating, value in zip(ratings(rows), values):
        grouped[str(band(rating))].append(value)
    return dict(grouped)


def peer_features(reference):
    found = {}
    for key, rows in group_by_band(reference, reference).items():
        values = {name: [row["features"].get(name) for row in rows] for name in INPUTS}
        found[key] = {name: sorted(v for v in column if v is not None) for name, column in values.items()}
    return found


def release_checks(test, titled, bands, coverage):
    flagged = test["operating_points"]["0.02"]["unmarked_flag_rate_wilson_95"]
    stress = titled["operating_points"]["0.02"]["unmarked_flag_rate"]
    return {
        "enough_test_accounts": test["positive_proxies"] >= 30 and test["accounts"] >= 500,
        "roc_auc_lower_95_at_least_0_60": test.get("roc_auc_bootstrap_95", [0])[0] >= 0.60,
        "unmarked_flag_rate_upper_95_at_most_4pct": bool(flagged) and flagged[1] <= 0.04,
        "titled_flag_rate_at_most_5pct": titled["accounts"] >= 50 and stress <= 0.05,
        "reference_covers_90pct_of_accounts": coverage >= REFERENCE_COVERAGE,
        "enough_validated_rating_bands": len(bands) >= MINIMUM_VALIDATED_BANDS,
    }

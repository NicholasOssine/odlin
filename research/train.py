from __future__ import annotations

import argparse
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from fairplay.accountmodel import INPUTS, feature_row, fit_blend, table
from fairplay.features import FEATURE_VERSION, score_eligibility, with_games
from fairplay.ml import (
    REFERENCE_COVERAGE,
    band,
    calibrated_scores,
    label,
    reference_coverage,
    summary_metrics,
    validated_rating_bands,
)
from fairplay.storage import ARTIFACTS, DATA, read_json, write_json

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


def train(rows, platform, pool, output):
    roles = {"train": [], "reference": [], "test": [], "titled": []}
    for row in rows:
        roles["train" if row["role"] == "validation" else row["role"]].append(row)
    inputs = {role: table([row["features"] for row in group]) for role, group in roles.items()}
    model = fit_blend(inputs["train"], labels(roles["train"]))
    references = group_by_band(roles["reference"], model.margin(inputs["reference"]).tolist())

    def evaluate(group):
        scores = calibrated_scores(ratings(roles[group]), model.margin(inputs[group]), references)
        return labels(roles[group]), scores

    y, scores = evaluate("test")
    test, titled = summary_metrics(y, scores), summary_metrics(*evaluate("titled"))
    by_band = {
        key: summary_metrics(y[indexes], scores[indexes])
        for key, indexes in group_by_band(roles["test"], range(len(y))).items()
    }
    bands = validated_rating_bands(by_band)
    counts = {key: len(values) for key, values in references.items()}
    checks = release_checks(test, titled, bands, reference_coverage(ratings(rows), counts))
    model.save(output)
    card = {
        "version": output.name,
        "platform": platform,
        "pool": pool,
        "created_at": time.time(),
        "feature_version": FEATURE_VERSION,
        "feature_names": INPUTS,
        "reference": references,
        "feature_reference": peer_features(roles["reference"]),
        "training_accounts": [row["account_id"] for row in rows],
        "test": test,
        "test_by_rating_band": by_band,
        "validated_rating_bands": bands,
        "titled_stress_test": titled,
        "promotion": {"eligible": all(checks.values()), "checks": checks},
    }
    write_json(output / "model-card.json", card)
    return card


def main():
    parser = argparse.ArgumentParser(description="Fit the account model and test it on unseen accounts")
    parser.add_argument("--platform", choices=["chess.com", "lichess"], default="chess.com")
    parser.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    parser.add_argument("--snapshots", type=Path)
    parser.add_argument("--activate", action="store_true", help="Score live accounts with this model")
    args = parser.parse_args()
    name = f"{args.platform}-{args.pool}"
    rows = load_rows(args.snapshots or DATA / f"{name}-snapshots")
    print(f"{len(rows)} accounts: {dict(Counter((row['role'], row['label']) for row in rows))}")
    version = f"{name}-{time.strftime('%Y%m%d-%H%M%S')}"
    card = train(rows, args.platform, args.pool, ARTIFACTS / version)
    point = card["test"]["operating_points"]["0.02"]
    print(
        f"{version}: ROC AUC {card['test'].get('roc_auc', float('nan')):.3f}, rating bands {card['validated_rating_bands']}"
    )
    print(f"Scores of 98+: closed {point['recall']}, unmarked {point['unmarked_flag_rate']}")
    print(f"Failed checks: {[key for key, passed in card['promotion']['checks'].items() if not passed]}")
    if args.activate:
        write_json(ARTIFACTS / f"active-{name}.json", {"version": version})


if __name__ == "__main__":
    main()

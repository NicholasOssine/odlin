from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from pathlib import Path

from .storage import ARTIFACTS, DATA, write_json

BANDS = [(0, 1199), (1200, 1599), (1600, 1999), (2000, 9999)]
CANDIDATES = {"blitz": [20, 30, 40, 50, 60, 75, 90], "rapid": [45, 60, 75, 90, 120, 150, 180, 240]}


def sampled_paths(directory: Path, limit: int):
    paths = sorted(directory.glob("*.json"))
    if len(paths) <= limit:
        return paths
    step = len(paths) / limit
    return [paths[min(len(paths) - 1, int(index * step))] for index in range(limit)]


def observations(directory: Path, pool: str, limit: int):
    grouped = {band: [] for band in BANDS}
    accounts = {band: 0 for band in BANDS}
    for path in sampled_paths(directory, limit):
        try:
            snap = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if snap.get("pool") != pool or str(snap.get("source_status", "")).startswith("closed"):
            continue
        rating = (snap.get("features") or {}).get("rating")
        band = next((one for one in BANDS if rating is not None and one[0] <= rating <= one[1]), None)
        if not band:
            continue
        accounts[band] += 1
        kept = 0
        for game in snap.get("games", []):
            for move in game.get("moves", []):
                remaining = move.get("clock_before")
                if remaining is None and move.get("clock_fraction") is not None and move.get("base"):
                    remaining = move["clock_fraction"] * move["base"]
                seconds, base, increment = move.get("seconds"), move.get("base"), move.get("increment", 0)
                if move.get("ply", 0) <= 16 or move.get("forced") or None in (remaining, seconds, base):
                    continue
                if not 8 <= remaining <= min(300, base * 0.7):
                    continue
                expected_budget = max(1, base / 40 + increment)
                grouped[band].append((float(remaining), math.log1p(float(seconds) / expected_budget)))
                kept += 1
                if kept >= 160:
                    break
            if kept >= 160:
                break
    return grouped, accounts


def breakpoint(rows, candidates):
    best = None
    for threshold in candidates:
        low = [pace for remaining, pace in rows if remaining <= threshold]
        high = [pace for remaining, pace in rows if threshold < remaining <= threshold * 2.2]
        if len(low) < 300 or len(high) < 300:
            continue
        low_median, high_median = statistics.median(low), statistics.median(high)
        effect = high_median - low_median
        if effect < 0.06:
            continue
        balance = min(len(low), len(high)) / max(len(low), len(high))
        score = effect * (0.65 + 0.35 * balance)
        if best is None or score > best[0]:
            best = (score, threshold, len(low) + len(high), low_median, high_median)
    return best


def fit(data_dir=DATA, output=ARTIFACTS / "time-pressure-thresholds.json", per_pool=3000):
    directories = {"rapid": data_dir / "rapid-final-snapshots", "blitz": data_dir / "blitz-snapshots"}
    result = {
        "version": "ordinary-player-pressure-v1",
        "created_at": time.time(),
        "method": "Piecewise median change in normalized move pace, using unmarked accounts; each account is capped to prevent high-volume players dominating.",
        "pools": {},
    }
    for pool, directory in directories.items():
        grouped, accounts = observations(directory, pool, per_pool)
        result["pools"][pool] = []
        for band in BANDS:
            found = breakpoint(grouped[band], CANDIDATES[pool])
            if not found:
                continue
            _, threshold, moves, low, high = found
            result["pools"][pool].append(
                {
                    "min_rating": band[0],
                    "max_rating": band[1],
                    "threshold_seconds": threshold,
                    "moves": moves,
                    "accounts": accounts[band],
                    "pace_change": round(high - low, 4),
                }
            )
    write_json(output, result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-pool", type=int, default=3000)
    args = parser.parse_args()
    print(json.dumps(fit(per_pool=args.per_pool), indent=2))


if __name__ == "__main__":
    main()

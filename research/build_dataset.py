from __future__ import annotations

import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "research"

SOURCES = {
    "chesscom-rapid": ["rapid-snapshots", "rapid-final-snapshots"],
    "chesscom-blitz": ["blitz-snapshots", "blitz-highband-snapshots"],
    "lichess-rapid": ["lichess-rapid-snapshots-wide", "lichess-rapid-snapshots"],
    "lichess-blitz": ["lichess-blitz-snapshots"],
}
MOVE_FIELDS = [
    "ply",
    "seconds",
    "branching",
    "clock_fraction",
    "eligible",
    "capture",
    "check",
    "forced",
    "recapture",
    "material",
]
META = [
    "username",
    "account_id",
    "platform",
    "pool",
    "feature_version",
    "source_status",
    "title",
    "cohort_role",
    "sampling_provenance",
    "feature_cutoff_at",
    "status_observed_at",
    "synthetic",
]


def compact(path: Path):
    try:
        snap = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    games = snap.get("games") or []
    if not games or "account_id" not in snap:
        return None
    row = {key: snap.get(key) for key in META}
    row["features"] = dict(snap.get("features") or {}) | (snap.get("trajectory_candidates") or {})
    row["coverage"] = snap.get("coverage")
    row["file"] = path.name
    row["game_ids"] = [g["id"] for g in games]
    row["opponents"] = [str(g.get("opponent", "")).lower() for g in games]
    control = [str(g.get("time_control", "0+0")).split("+") for g in games]
    row["games"] = np.array(
        [
            [
                g["rating"],
                g["opponent_rating"],
                g["score"],
                g["ended_at"],
                float(c[0]),
                float(c[1]) if len(c) > 1 else 0,
                g.get("total_moves", 0),
            ]
            for g, c in zip(games, control)
        ],
        dtype=np.float64,
    )
    row["moves"] = np.array(
        [
            [i] + [np.nan if m.get(k) is None else float(m[k]) for k in MOVE_FIELDS]
            for i, g in enumerate(games)
            for m in g.get("moves", [])
        ],
        dtype=np.float32,
    ).reshape(-1, len(MOVE_FIELDS) + 1)
    return row


def main():
    OUT.mkdir(exist_ok=True)
    wanted = sys.argv[1:] or list(SOURCES)
    with Pool(12) as pool:
        for name in wanted:
            seen, paths = set(), []
            for folder in SOURCES[name]:
                for path in sorted((DATA / folder).glob("*.json")):
                    if path.name not in seen:
                        seen.add(path.name)
                        paths.append(path)
            rows, accounts = [], set()
            for count, row in enumerate(pool.imap(compact, paths, chunksize=20), 1):
                if row and row["account_id"] not in accounts:
                    accounts.add(row["account_id"])
                    rows.append(row)
                if count % 2000 == 0:
                    print(name, count, "/", len(paths), flush=True)
            with open(OUT / f"{name}.pkl", "wb") as handle:
                pickle.dump(rows, handle, protocol=5)
            print(name, "wrote", len(rows), flush=True)


if __name__ == "__main__":
    main()

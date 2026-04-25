from __future__ import annotations

import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fairplay.features import median, score_eligibility, with_games_recomputed
from fairplay.ml import label
from fairplay.signals import form_signals, game_vectors, tempo_signals
from research.build_dataset import MOVE_FIELDS, OUT, SOURCES

ENGINE_DIRS = {
    "chesscom-rapid": ["rapid-engine-v3", "rapid-engine-features"],
    "chesscom-blitz": ["blitz-engine-v3"],
}


def game_dicts(row):
    moves = [[] for _ in row["game_ids"]]
    for values in row["moves"].tolist():
        move = {name: (None if value != value else value) for name, value in zip(MOVE_FIELDS, values[1:])}
        move["eligible"], move["forced"], move["recapture"] = (
            bool(move["eligible"]),
            bool(move["forced"]),
            bool(move["recapture"]),
        )
        moves[int(values[0])].append(move)
    games = []
    for index, (rating, opponent, score, ended, base, increment, total) in enumerate(row["games"].tolist()):
        own = moves[index]
        games.append(
            {
                "id": row["game_ids"][index],
                "opponent": row["opponents"][index],
                "rating": rating,
                "opponent_rating": opponent,
                "score": score,
                "expected_score": 1 / (1 + 10 ** (max(-1500, min(1500, opponent - rating)) / 400)),
                "ended_at": ended,
                "total_moves": total,
                "time_control": f"{int(base)}+{int(increment)}",
                "moves": own,
                "invalid_clocks": 0,
                "median_seconds": median([m["seconds"] for m in own if m["eligible"]]),
            }
        )
    return games


def engine_positions(pool_name, file_name, account_id):
    for folder in ENGINE_DIRS.get(pool_name, []):
        path = ROOT / "data" / folder / file_name
        if path.exists():
            data = json.loads(path.read_bytes())
            if data.get("account_id") == account_id and data.get("positions"):
                return data["positions"]
    return []


def build_row(job):
    name, row, crossing = job
    games = game_dicts(row)
    kept = [g for g in games if g["id"] not in crossing]
    if not kept:
        return None
    snap = {"features": row["features"], "coverage": dict(row["coverage"] or {}), "games": games}
    if len(kept) != len(games):
        snap = with_games_recomputed(snap, kept)
    target = label(dict(source_status=row["source_status"]))
    if target == 1:
        losses = [g for g in kept if g["score"] == 0]
        short = sum(g["total_moves"] <= 10 for g in losses) / max(1, len(losses))
        if short >= 0.2 or (
            (snap["features"].get("opponent_repeat_share") or 0) >= 0.5 and len(losses) >= 10
        ):
            target = None
    if target is None or not score_eligibility(snap):
        return None
    included = {g["id"] for g in kept}
    positions = [
        p for p in engine_positions(name, row["file"], row["account_id"]) if p.get("game_id") in included
    ]
    return {
        "username": row["username"],
        "account_id": row["account_id"],
        "label": target,
        "title": row["title"],
        "role": row["cohort_role"],
        "rating": snap["features"]["rating"],
        "sources": "+".join(
            sorted(Path(v).name for v in (row["sampling_provenance"] or {}).get("discovery_files", []))
        ),
        "features": dict(snap["features"]) | form_signals(kept) | tempo_signals(kept),
        "positions": positions,
        "sequence": game_vectors(kept),
    }


def main():
    names = sys.argv[1:] or list(SOURCES)
    with Pool(12) as pool:
        for name in names:
            with open(OUT / f"{name}.pkl", "rb") as handle:
                rows = pickle.load(handle)
            owners, crossing = {}, set()
            for row in rows:
                for game in row["game_ids"]:
                    if owners.setdefault(game, row["account_id"]) != row["account_id"]:
                        crossing.add(game)
            jobs = [(name, row, crossing & set(row["game_ids"])) for row in rows]
            table = [row for row in pool.map(build_row, jobs, chunksize=20) if row]
            with open(OUT / f"{name}.table.pkl", "wb") as handle:
                pickle.dump(table, handle, protocol=5)
            count = lambda test: sum(map(test, table))
            print(
                name,
                "rows",
                len(table),
                "positive",
                count(lambda r: r["label"] == 1),
                "titled",
                count(lambda r: bool(r["title"])),
                "engine",
                count(lambda r: bool(r["positions"])),
                "engine positive",
                count(lambda r: bool(r["positions"]) and r["label"] == 1),
                {
                    role: count(lambda r: r["role"] == role)
                    for role in ["train", "validation", "reference", "test", None]
                },
                flush=True,
            )


if __name__ == "__main__":
    main()

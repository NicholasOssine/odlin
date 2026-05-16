from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from fairplay.chesscom import ChessCom
from fairplay.lichess import Lichess
from fairplay.ml import CLOSED, band
from fairplay.source import SourceError
from fairplay.storage import DATA, read_json, write_json

SOURCES = {"chess.com": ChessCom, "lichess": Lichess}
BATCH = 300
PROFILE_AGE = 14 * 86400


def opponents(client, seed, pool):
    found = {}
    for game in client.history(seed, target_pool=pool, target_games=150)["games"]:
        if not game.get("rated") or game.get("rules") != "chess" or game.get("time_class") != pool:
            continue
        for side in ("white", "black"):
            name = game[side]["username"].lower()
            if name != seed.lower():
                found[name] = band(game[side]["rating"])
    return found


def balanced(candidates, limit):
    by_band = defaultdict(list)
    for name in sorted(candidates):
        by_band[candidates[name]].append(name)
    order = []
    while len(order) < limit and any(by_band.values()):
        order += [names.pop(0) for _, names in sorted(by_band.items()) if names]
    return order[:limit]


def discover(client, seeds, pool, limit, output):
    state = read_json(output, {"seeds": {}, "accounts": {}})
    for seed in seeds:
        if seed not in state["seeds"]:
            try:
                state["seeds"][seed] = opponents(client, seed, pool)
            except SourceError as exc:
                if exc.code != "not_found":
                    raise
                state["seeds"][seed] = {}
            write_json(output, state)
    candidates = {name: value for found in state["seeds"].values() for name, value in found.items()}
    wanted = [name for name in balanced(candidates, limit) if name not in state["accounts"]]
    for start in range(0, len(wanted), BATCH):
        batch = wanted[start : start + BATCH]
        for name, profile in client.profiles(batch, ttl=PROFILE_AGE).items():
            state["accounts"][name] = {"rating_band": candidates[name], "profile": profile}
        write_json(output, state)
    return state["accounts"]


def main():
    parser = argparse.ArgumentParser(
        description="Find opponents of seed players and read their public status"
    )
    parser.add_argument("seeds", type=Path, help="Text file with one username per line")
    parser.add_argument("--platform", choices=list(SOURCES), default="chess.com")
    parser.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    parser.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args()
    output = DATA / f"{args.platform}-{args.pool}-accounts.json"
    seeds = args.seeds.read_text(encoding="utf-8").split()
    with SOURCES[args.platform]() as client:
        accounts = discover(client, seeds, args.pool, args.limit, output)
    closed = Counter(a["rating_band"] for a in accounts.values() if a["profile"]["status"] == CLOSED)
    print(f"{len(accounts)} accounts in {output}, closed by rating band: {dict(sorted(closed.items()))}")


if __name__ == "__main__":
    main()

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .chesscom import ChessCom, SourceError, normalize_username
from .features import snapshot
from .ml import active_scorer, band, label
from .reports import build_report
from .storage import DATA, read_json, write_json


def months_back(offset, count=2):
    now = datetime.now(timezone.utc)
    index = now.year * 12 + now.month - 1 - offset
    return [f"{(index - i) // 12:04d}/{(index - i) % 12 + 1:02d}" for i in range(count)]


def names(path):
    return list(
        dict.fromkeys(
            normalize_username(v)
            for v in Path(path).read_text(encoding="utf-8-sig").splitlines()
            if v.strip() and not v.startswith("#")
        )
    )


def discover(args):
    state = read_json(
        args.output, {"candidates": {}, "seeds_done": [], "checked": {}, "created_at": time.time()}
    )
    for seed in names(args.seeds):
        if seed in state["seeds_done"]:
            continue
        history = ChessCom().history(seed, months=2, archive_months=months_back(args.months_ago))
        for game in history["games"]:
            if not game.get("rated") or game.get("rules") != "chess" or game.get("time_class") != args.pool:
                continue
            for side in ["white", "black"]:
                player = game[side]
                name = normalize_username(player["username"])
                if name != seed:
                    state["candidates"].setdefault(
                        name,
                        {
                            "rating_band": band(player["rating"]),
                            "seed": seed,
                            "game": game.get("url"),
                            "pool": args.pool,
                        },
                    )
        state["seeds_done"].append(seed)
        write_json(args.output, state)
    buckets = {}
    for name, info in state["candidates"].items():
        if name not in state["checked"]:
            buckets.setdefault(info["rating_band"], []).append(name)
    checked = 0
    while any(buckets.values()) and checked < args.limit:
        for rating_band in sorted(buckets):
            if not buckets[rating_band] or checked >= args.limit:
                continue
            name = buckets[rating_band].pop(0)
            try:
                client = ChessCom()
                profile = client.get(f"/player/{name}")
                state["checked"][name] = {
                    "status": profile.get("status"),
                    "observed_at": client.observations[-1]["fetched_at"],
                    "title": profile.get("title"),
                    "rating_band": rating_band,
                }
            except SourceError as exc:
                if exc.code != "not_found":
                    raise
                state["checked"][name] = {
                    "status": "unavailable",
                    "observed_at": time.time(),
                    "rating_band": rating_band,
                }
            checked += 1
            write_json(args.output, state)
    statuses = [v["status"] for v in state["checked"].values()]
    print(
        json.dumps(
            {
                "candidates": len(state["candidates"]),
                "checked": len(statuses),
                "closure_proxies": statuses.count("closed:fair_play_violations"),
                "closure_yield": statuses.count("closed:fair_play_violations") / max(1, len(statuses)),
                "checkpoint": str(args.output),
            },
            indent=2,
        )
    )


def collect(args):
    args.output.mkdir(parents=True, exist_ok=True)
    successes, unavailable = 0, 0
    for username in names(args.usernames)[: args.limit]:
        path = args.output / f"{username}-{args.pool}.json"
        if path.exists() and not args.refresh:
            continue
        try:
            history = ChessCom().history(
                username,
                months=3,
                archive_months=months_back(args.months_ago, 3) if args.months_ago else None,
                refresh=args.refresh,
            )
            snap = snapshot(history, args.pool)
            write_json(path, snap)
            write_json(args.output / "history" / f"{username}-{args.pool}-{time.time_ns()}.json", snap)
            successes += 1
            print(f"{username}: {snap['coverage']['games']} games; label={label(snap)}", flush=True)
        except SourceError as exc:
            write_json(
                args.output / f"{username}-{args.pool}.error.json",
                {"code": exc.code, "message": str(exc), "observed_at": time.time()},
            )
            if exc.code not in {"not_found", "budget_exceeded"}:
                raise
            unavailable += 1
    print(json.dumps({"new_snapshots": successes, "unavailable": unavailable}))


def main():
    parser = argparse.ArgumentParser(
        description="Fairplay Lab: local public-history research. All scores are experimental reference percentiles."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect", help="Analyze one real account; abstain without a trained model")
    inspect.add_argument("username")
    inspect.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    inspect.add_argument("--output", type=Path, default=DATA / "latest-report.json")
    crawl = sub.add_parser("discover", help="Find historical opponents and measure public closure yield")
    crawl.add_argument("--seeds", required=True, type=Path)
    crawl.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    crawl.add_argument("--months-ago", type=int, choices=range(4, 15), default=8)
    crawl.add_argument("--limit", type=int, default=100)
    crawl.add_argument("--output", type=Path, default=DATA / "discovery.json")
    collection = sub.add_parser("collect", help="Create resumable account snapshots from a username file")
    collection.add_argument("--usernames", required=True, type=Path)
    collection.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    collection.add_argument("--limit", type=int, default=100)
    collection.add_argument("--months-ago", type=int, choices=range(0, 15), default=0)
    collection.add_argument("--refresh", action="store_true")
    collection.add_argument("--output", type=Path, default=DATA / "snapshots")
    recheck = sub.add_parser(
        "recheck", help="Refresh statuses for a known username cohort; preserve dated observations"
    )
    recheck.add_argument("--usernames", required=True, type=Path)
    recheck.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            snap = snapshot(ChessCom().history(args.username), args.pool)
            report = build_report(snap, active_scorer(args.pool))
            write_json(args.output, report)
            print(
                json.dumps(
                    {
                        "file": str(args.output),
                        "games": report["coverage"]["games"],
                        "scoring": report["scoring"],
                    },
                    indent=2,
                )
            )
        elif args.command == "discover":
            discover(args)
        elif args.command == "collect":
            collect(args)
        elif args.command == "recheck":
            for name in names(args.usernames)[: args.limit]:
                profile = ChessCom().get(f"/player/{name}", refresh=True)
                print(
                    json.dumps(
                        {"username": name, "status": profile.get("status"), "observed_at": time.time()}
                    ),
                    flush=True,
                )
    except (ValueError, SourceError, FileNotFoundError, TimeoutError, FileExistsError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

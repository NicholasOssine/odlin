from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .chesscom import ChessCom, SourceError
from .features import FEATURE_VERSION, score_eligibility, snapshot
from .gamemodel import VARIANTS as GAME_VARIANTS
from .gamemodel import GameScorer, train_games
from .lichess import BULK_ACCOUNTS, Lichess, normalize_username
from .ml import Scorer, active_scorer, band, label, train
from .reports import build_report
from .storage import ARTIFACTS, DATA, read_json, write_json

PROVENANCE_KEPT = 8
DATASET_TTL = 14 * 86400
CHECKPOINT_EVERY = 25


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
        args.output,
        {"candidates": {}, "seeds_done": [], "seeds_failed": {}, "checked": {}, "created_at": time.time()},
    )
    state.setdefault("seeds_failed", {})
    for seed in names(args.seeds):
        if seed in state["seeds_done"] or seed in state["seeds_failed"]:
            continue
        try:
            history = (
                Lichess().history(seed, target_pool=args.pool, target_games=150)
                if args.platform == "lichess"
                else ChessCom().history(seed, months=2, archive_months=months_back(args.months_ago))
            )
        except SourceError as exc:
            if exc.code in {"not_found", "budget_exceeded"}:
                state["seeds_failed"][seed] = {"code": exc.code, "observed_at": time.time()}
                write_json(args.output, state)
                continue
            raise
        for game in history["games"]:
            if not game.get("rated") or game.get("rules") != "chess" or game.get("time_class") != args.pool:
                continue
            for side in ["white", "black"]:
                player = game[side]
                name = normalize_username(player["username"])
                if name != seed:
                    candidate = state["candidates"].setdefault(
                        name,
                        {
                            "rating_band": band(player["rating"]),
                            "seed": seed,
                            "game": game.get("url"),
                            "pool": args.pool,
                        },
                    )
                    provenance = candidate.setdefault("provenance", [])
                    observation = {
                        "seed": seed,
                        "game": game.get("url"),
                        "rating_band": band(player["rating"]),
                        "pool": args.pool,
                    }
                    if observation not in provenance and len(provenance) < PROVENANCE_KEPT:
                        provenance.append(observation)
        state["seeds_done"].append(seed)
        write_json(args.output, state)
    buckets = {}
    for name, info in state["candidates"].items():
        if name not in state["checked"]:
            buckets.setdefault(info["rating_band"], []).append(name)
    for rating_band in buckets:
        buckets[rating_band].sort(
            key=lambda value: hashlib.sha256(f"{state['created_at']}:{value}".encode()).digest()
        )
    checked = len(state["checked"])
    while any(buckets.values()) and checked < args.limit:
        for rating_band in sorted(buckets):
            if not buckets[rating_band] or checked >= args.limit:
                continue
            name = buckets[rating_band].pop(0)
            try:
                client = Lichess() if args.platform == "lichess" else ChessCom()
                profile = (
                    client.profile(name) if args.platform == "lichess" else client.get(f"/player/{name}")
                )
                source = state["candidates"][name]
                state["checked"][name] = {
                    "status": profile.get("status"),
                    "observed_at": client.observations[-1]["fetched_at"],
                    "title": profile.get("title"),
                    "rating_band": rating_band,
                    "discovery_seed": source.get("seed"),
                    "provenance": source.get("provenance", []),
                }
            except SourceError as exc:
                if exc.code != "not_found":
                    write_json(args.output, state)
                    raise
                state["checked"][name] = {
                    "status": "unavailable",
                    "observed_at": time.time(),
                    "rating_band": rating_band,
                }
            checked += 1
            if checked % CHECKPOINT_EVERY == 0:
                write_json(args.output, state)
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


def seed_controls(args):
    state = read_json(
        args.output,
        {"candidates": {}, "seeds_done": [], "seeds_failed": {}, "checked": {}, "created_at": time.time()},
    )
    with ChessCom() as client:
        for username in names(args.seeds):
            if len(state["checked"]) >= args.limit:
                break
            if username in state["checked"] or username in state["seeds_failed"]:
                continue
            try:
                profile = client.get(f"/player/{username}")
                stats = client.get(f"/player/{username}/stats")
                rating = ((stats.get(f"chess_{args.pool}") or {}).get("last") or {}).get("rating")
                if rating is None:
                    state["seeds_failed"][username] = {"code": "no_pool_rating", "observed_at": time.time()}
                else:
                    rating_band = band(rating)
                    state["candidates"][username] = {
                        "rating_band": rating_band,
                        "seed": username,
                        "pool": args.pool,
                        "provenance": [
                            {
                                "seed": username,
                                "frame": "direct_seed_stress_control",
                                "rating_band": rating_band,
                                "pool": args.pool,
                            }
                        ],
                    }
                    state["checked"][username] = {
                        "status": profile.get("status"),
                        "observed_at": client.observations[-1]["fetched_at"],
                        "title": profile.get("title"),
                        "rating_band": rating_band,
                        "discovery_seed": username,
                        "provenance": state["candidates"][username]["provenance"],
                    }
            except SourceError as exc:
                if exc.code not in {"not_found", "budget_exceeded"}:
                    write_json(args.output, state)
                    raise
                state["seeds_failed"][username] = {"code": exc.code, "observed_at": time.time()}
            write_json(args.output, state)
    print(
        json.dumps(
            {
                "checked": len(state["checked"]),
                "titled": sum(bool(v.get("title")) for v in state["checked"].values()),
                "checkpoint": str(args.output),
            },
            indent=2,
        )
    )


def retries_sparse_titled(platform, role, eligible):
    return platform != "lichess" and role == "titled" and not eligible


def _stable_order(values, seed):
    return sorted(values, key=lambda value: hashlib.sha256(f"{seed}:{value}".encode()).digest())


def plan_cohort(
    discoveries,
    pool,
    controls_per_positive=5,
    reference_per_band=100,
    seed=42,
    max_positives_per_band=None,
    max_titled=None,
    extra_reference_per_band=0,
):
    observed = {}
    for path in discoveries:
        state = read_json(path, {})
        for username, info in state.get("checked", {}).items():
            if info.get("rating_band") is None:
                continue
            row = observed.setdefault(username, dict(info, discovery_files=[], provenance=[]))
            row["discovery_files"].append(str(path))
            for item in info.get("provenance", []):
                if item not in row["provenance"]:
                    row["provenance"].append(item)
    positives = {
        name: row
        for name, row in observed.items()
        if row.get("status") == "closed:fair_play_violations" and not row.get("title")
    }
    controls = {
        name: row
        for name, row in observed.items()
        if row.get("status") in {"basic", "premium", "mod", "staff"} and not row.get("title")
    }
    titled_controls = {
        name: row
        for name, row in observed.items()
        if row.get("status") in {"basic", "premium", "mod", "staff"} and row.get("title")
    }
    entries, shortages = {}, {}
    bands = sorted({row["rating_band"] for row in positives.values()})
    for rating_band in bands:
        band_positives = _stable_order(
            [n for n, r in positives.items() if r["rating_band"] == rating_band],
            f"{seed}:positive:{rating_band}",
        )[:max_positives_per_band]
        band_controls = _stable_order(
            [n for n, r in controls.items() if r["rating_band"] == rating_band],
            f"{seed}:control:{rating_band}",
        )
        matched_target = controls_per_positive * len(band_positives)
        required = reference_per_band + matched_target
        if len(band_controls) < required:
            available_reference = min(reference_per_band, len(band_controls))
            available_matched = max(0, len(band_controls) - available_reference)
            shortages[str(rating_band)] = {
                "positive_proxies": len(band_positives),
                "reference_controls": available_reference,
                "reference_target": reference_per_band,
                "matched_controls": available_matched,
                "matched_target": matched_target,
            }
            if available_reference < reference_per_band or available_matched < len(band_positives):
                continue
        reference = band_controls[:reference_per_band]
        matched = band_controls[reference_per_band : min(required, len(band_controls))]
        reference = reference + band_controls[required : required + extra_reference_per_band]
        for index, username in enumerate(band_positives):
            role = (
                "train"
                if index / max(1, len(band_positives)) < 0.6
                else "validation"
                if index / len(band_positives) < 0.8
                else "test"
            )
            entries[username] = dict(
                positives[username], username=username, label="positive_proxy", cohort_role=role
            )
        for index, username in enumerate(matched):
            role = (
                "train"
                if index / max(1, len(matched)) < 0.6
                else "validation"
                if index / len(matched) < 0.8
                else "test"
            )
            entries[username] = dict(
                controls[username], username=username, label="unmarked_control", cohort_role=role
            )
        for username in reference:
            entries[username] = dict(
                controls[username], username=username, label="unmarked_control", cohort_role="reference"
            )
    for username in _stable_order(titled_controls, f"{seed}:titled")[:max_titled]:
        if username not in entries:
            entries[username] = dict(
                titled_controls[username],
                username=username,
                label="titled_stress_control",
                cohort_role="titled",
            )
    return {
        "schema_version": 1,
        "pool": pool,
        "created_at": time.time(),
        "random_seed": seed,
        "controls_per_positive": controls_per_positive,
        "reference_per_band": reference_per_band,
        "max_positives_per_band": max_positives_per_band,
        "max_titled": max_titled,
        "extra_reference_per_band": extra_reference_per_band,
        "entries": entries,
        "shortages": shortages,
        "limitations": [
            "Public fair-play closures are outcome proxies, not verified engine-use labels.",
            "Unmarked accounts are censored controls and may later close.",
            "The cohort inherits the coverage limits of its documented discovery seeds.",
        ],
    }


def make_cohort(args):
    manifest = plan_cohort(
        args.discoveries,
        args.pool,
        args.controls_per_positive,
        args.reference_per_band,
        args.seed,
        args.max_positives_per_band,
        args.max_titled,
        args.extra_reference_per_band,
    )
    write_json(args.output, manifest)
    usernames_path = args.output.with_suffix(".txt")
    usernames_path.write_text("\n".join(manifest["entries"]) + "\n", encoding="utf-8")
    counts = {}
    for row in manifest["entries"].values():
        key = f"{row['cohort_role']}:{row['label']}"
        counts[key] = counts.get(key, 0) + 1
    print(
        json.dumps(
            {
                "manifest": str(args.output),
                "usernames": str(usernames_path),
                "counts": counts,
                "shortages": manifest["shortages"],
            },
            indent=2,
        )
    )


def collection_order(entries, pool):
    priority = {"reference": 0, "titled": 1}
    return sorted(
        _stable_order(entries, f"collect:{pool}"),
        key=lambda name: priority.get(entries[name].get("cohort_role"), 2),
    )


def collect(args):
    args.output.mkdir(parents=True, exist_ok=True)
    successes, unavailable, deferred = 0, 0, 0
    manifest = read_json(args.manifest, {}) if args.manifest else {}
    requested = (
        collection_order(manifest.get("entries", {}), args.pool) if args.manifest else names(args.usernames)
    )
    source = Lichess if getattr(args, "platform", "chess.com") == "lichess" else ChessCom
    profiles_path = args.output.with_name(args.output.name + "-profiles.json")
    profiles = read_json(profiles_path, {}) if args.platform == "lichess" else {}
    for path in getattr(args, "profiles", None) or []:
        for name, info in read_json(path, {}).get("checked", {}).items():
            found = info.get("profile") or (
                {
                    "username": name,
                    "player_id": name,
                    "joined": None,
                    "status": info["status"],
                    "title": info.get("title"),
                }
                if info.get("status")
                else None
            )
            if found:
                profiles.setdefault(name, found)
    with source() as client:
        if args.platform == "lichess":
            wanted = sorted(requested[: args.limit])
            outstanding = {
                name
                for name in wanted
                if name not in profiles
                and (args.refresh or not (args.output / f"{name}-{args.pool}.json").exists())
            }
            for start in range(0, len(wanted), BULK_ACCOUNTS):
                chunk = wanted[start : start + BULK_ACCOUNTS]
                if outstanding.isdisjoint(chunk):
                    continue
                try:
                    profiles.update(client.statuses(chunk, refresh=args.refresh, ttl=DATASET_TTL))
                except SourceError as exc:
                    if exc.code != "rate_limited":
                        raise
                    print(
                        f"Bulk profiles paused by the platform; reading the rest one at a time. {len(profiles)} cached.",
                        flush=True,
                    )
                    break
                write_json(profiles_path, profiles)
        for username in requested[: args.limit]:
            path = args.output / f"{username}-{args.pool}.json"
            if path.exists() and not args.refresh:
                retry_sparse_titled = False
                if args.manifest:
                    snap = read_json(path)
                    planned = manifest["entries"][username]
                    current = (
                        snap.get("cohort_role"),
                        snap.get("sampling_provenance"),
                        snap.get("feature_version"),
                    )
                    snap["cohort_role"] = planned["cohort_role"]
                    snap["sampling_provenance"] = {
                        k: planned.get(k)
                        for k in ["label", "rating_band", "discovery_seed", "discovery_files", "provenance"]
                    }
                    snap["feature_version"] = FEATURE_VERSION
                    if current != (snap["cohort_role"], snap["sampling_provenance"], snap["feature_version"]):
                        write_json(path, snap)
                    retry_sparse_titled = retries_sparse_titled(
                        args.platform, planned.get("cohort_role"), score_eligibility(snap)
                    )
                if not retry_sparse_titled:
                    continue
            if args.platform == "lichess" and getattr(args, "profiles", None) and username not in profiles:
                deferred += 1
                continue
            try:
                titled_history = bool(
                    args.manifest and manifest["entries"][username].get("cohort_role") == "titled"
                )
                history_months = 24 if titled_history else 3
                history = (
                    client.history(
                        username,
                        months=3,
                        refresh=args.refresh,
                        target_pool=args.pool,
                        target_games=args.max_games,
                        ttl=DATASET_TTL if args.manifest else 6 * 3600,
                        profile=profiles.get(username),
                    )
                    if args.platform == "lichess"
                    else client.history(
                        username,
                        months=history_months,
                        archive_months=months_back(args.months_ago, history_months)
                        if args.months_ago
                        else None,
                        refresh=args.refresh,
                        target_pool=args.pool,
                        target_games=args.max_games,
                    )
                )
                snap = snapshot(history, args.pool, max_games=args.max_games)
                if args.manifest:
                    planned = manifest["entries"][username]
                    snap["cohort_role"] = planned["cohort_role"]
                    snap["sampling_provenance"] = {
                        k: planned.get(k)
                        for k in ["label", "rating_band", "discovery_seed", "discovery_files", "provenance"]
                    }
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
    print(
        json.dumps(
            {"new_snapshots": successes, "unavailable": unavailable, "deferred_without_profile": deferred}
        )
    )


def main():
    parser = argparse.ArgumentParser(
        description="Fairplay Lab: local public-history research. All scores are experimental reference percentiles."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect", help="Analyze one real account; abstain without a trained model")
    inspect.add_argument("username")
    inspect.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    inspect.add_argument("--platform", choices=["chess.com", "lichess"], default="chess.com")
    inspect.add_argument("--output", type=Path, default=DATA / "latest-report.json")
    crawl = sub.add_parser("discover", help="Find historical opponents and measure public closure yield")
    crawl.add_argument("--seeds", required=True, type=Path)
    crawl.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    crawl.add_argument("--months-ago", type=int, choices=range(4, 15), default=8)
    crawl.add_argument("--limit", type=int, default=100)
    crawl.add_argument("--output", type=Path, default=DATA / "discovery.json")
    collection = sub.add_parser("collect", help="Create resumable account snapshots from a username file")
    source = collection.add_mutually_exclusive_group(required=True)
    source.add_argument("--usernames", type=Path)
    source.add_argument("--manifest", type=Path, help="Frozen cohort manifest created by the cohort command")
    collection.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    collection.add_argument("--platform", choices=["chess.com", "lichess"], default="chess.com")
    collection.add_argument("--limit", type=int, default=100)
    collection.add_argument("--months-ago", type=int, choices=range(0, 15), default=0)
    collection.add_argument("--refresh", action="store_true")
    collection.add_argument(
        "--max-games",
        type=int,
        choices=[25, 50, 100, 150],
        default=50,
        help="Recent games retained per account; use the same window for collection, engine enrichment and training",
    )
    collection.add_argument(
        "--profiles",
        nargs="+",
        type=Path,
        help="Status checkpoints whose bulk-read profiles collection should reuse instead of reading each account again",
    )
    collection.add_argument("--output", type=Path, default=DATA / "snapshots")
    cohort = sub.add_parser("cohort", help="Freeze a rating-stratified same-frame cohort before collection")
    cohort.add_argument("--discoveries", required=True, nargs="+", type=Path)
    cohort.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    cohort.add_argument("--controls-per-positive", type=int, default=5)
    cohort.add_argument("--reference-per-band", type=int, default=100)
    cohort.add_argument("--seed", type=int, default=42)
    cohort.add_argument(
        "--max-positives-per-band",
        type=int,
        help="Cap closures used per rating band so one band cannot consume the whole collection budget",
    )
    cohort.add_argument(
        "--max-titled",
        type=int,
        help="Cap the titled stress cohort; it only has to be large enough to measure a flag rate",
    )
    cohort.add_argument(
        "--extra-reference-per-band",
        type=int,
        default=0,
        help="Add reference accounts from controls the band was not using, leaving every existing assignment alone",
    )
    cohort.add_argument("--output", type=Path, default=DATA / "cohort-manifest.json")
    fitting = sub.add_parser(
        "train", help="Fit independent timing norm and classifier; write inactive research artifact"
    )
    fitting.add_argument("--dataset", type=Path, default=DATA / "snapshots")
    fitting.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    fitting.add_argument("--platform", choices=["chess.com", "lichess"], default="chess.com")
    fitting.add_argument("--version", default=datetime.now(timezone.utc).strftime("research-%Y%m%d-%H%M%S"))
    fitting.add_argument(
        "--temporal-boundaries",
        nargs=3,
        metavar=("TRAIN_END", "VALIDATION_END", "REFERENCE_END"),
        help="ISO dates; otherwise uses explicitly retrospective account splits",
    )
    fitting.add_argument("--window-games", type=int)
    game_fitting = sub.add_parser(
        "train-games", help="Fit a game-level classifier from full snapshots and engine sidecars"
    )
    game_fitting.add_argument("--dataset", type=Path, default=DATA / "rapid-snapshots")
    game_fitting.add_argument("--engine-dataset", type=Path, default=DATA / "rapid-engine-v3")
    game_fitting.add_argument(
        "--source", required=True, help="Account artifact whose timing norm and scale this game model reuses"
    )
    game_fitting.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    game_fitting.add_argument("--platform", choices=["chess.com", "lichess"], default="chess.com")
    game_fitting.add_argument("--version", default=datetime.now(timezone.utc).strftime("game-%Y%m%d-%H%M%S"))
    game_fitting.add_argument("--limit", type=int, help="Read only the first N snapshots; for pilots")
    game_fitting.add_argument(
        "--variant",
        choices=sorted(GAME_VARIANTS),
        default="rating-blind",
        help="Feature set; the default withholds raw rating so the model cannot profile by strength",
    )
    game_fitting.add_argument("--cache", type=Path, help="Reuse or write collected per-game rows")
    game_fitting.add_argument(
        "--transfer-cache",
        type=Path,
        help="Borrow another pool's training games; validation, reference and test stay in this pool",
    )
    game_fitting.add_argument(
        "--transfer-engine-dataset", type=Path, help="Engine sidecars for the borrowed pool"
    )
    game_activate = sub.add_parser(
        "activate-game", help="Opt into a locally trained game model after reviewing its card"
    )
    game_activate.add_argument("version")
    game_activate.add_argument(
        "--allow-unvalidated",
        action="store_true",
        help="Activate as explicitly experimental even if the promotion gate fails",
    )
    activate = sub.add_parser(
        "activate", help="Opt into a locally trained research model after reviewing its model card"
    )
    activate.add_argument("version")
    recheck = sub.add_parser(
        "recheck", help="Refresh statuses for a known username cohort; preserve dated observations"
    )
    recheck.add_argument("--usernames", required=True, type=Path)
    recheck.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            source = Lichess if args.platform == "lichess" else ChessCom
            snap = snapshot(source().history(args.username), args.pool)
            report = build_report(snap, active_scorer(args.pool, args.platform))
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
        elif args.command == "cohort":
            make_cohort(args)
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
        elif args.command == "train":
            output = (ARTIFACTS / args.version).resolve()
            if output.parent != ARTIFACTS.resolve():
                raise ValueError("Version must be a simple directory name")
            rows = [
                read_json(p)
                for p in sorted(args.dataset.glob("*.json"))
                if not p.name.endswith(".error.json")
            ]
            temporal = (
                [
                    datetime.fromisoformat(v).replace(tzinfo=timezone.utc).timestamp()
                    for v in args.temporal_boundaries
                ]
                if args.temporal_boundaries
                else None
            )
            if temporal and not temporal[0] < temporal[1] < temporal[2]:
                raise ValueError("Temporal boundaries must be increasing")
            card = train(rows, output, args.pool, temporal, args.platform, window_games=args.window_games)
            print(
                json.dumps(
                    {k: card[k] for k in ["version", "classifier", "test", "timing_seconds", "limitations"]},
                    indent=2,
                )
            )
        elif args.command == "train-games":
            output = (ARTIFACTS / args.version).resolve()
            source = (ARTIFACTS / args.source).resolve()
            if output.parent != ARTIFACTS.resolve() or source.parent != ARTIFACTS.resolve():
                raise ValueError("Version and source must be simple directory names")
            card = train_games(
                args.dataset,
                args.engine_dataset,
                source,
                output,
                args.pool,
                args.platform,
                on_progress=lambda index, total, rows: print(
                    f"{index}/{total} snapshots, {rows} games", flush=True
                ),
                limit=args.limit,
                features=GAME_VARIANTS[args.variant](),
                cache=args.cache,
                transfer_cache=args.transfer_cache,
                transfer_engine_dir=args.transfer_engine_dataset,
            )
            print(
                json.dumps(
                    {
                        k: card[k]
                        for k in [
                            "version",
                            "counts",
                            "validation",
                            "test",
                            "titled_stress_test",
                            "limitations",
                        ]
                    },
                    indent=2,
                )
            )
        elif args.command == "activate-game":
            directory = (ARTIFACTS / args.version).resolve()
            if directory.parent != ARTIFACTS.resolve():
                raise ValueError("Invalid model version")
            scorer = GameScorer(directory)
            if not scorer.card.get("promotion", {}).get("eligible") and not args.allow_unvalidated:
                raise ValueError("Game candidate failed the promotion gate and cannot be activated.")
            write_json(
                ARTIFACTS / f"active-game-{scorer.card['platform']}-{scorer.card['pool']}.json",
                {"version": args.version},
            )
            print(
                "Game model activated for local research. Ranks stay experimental and abstain without an engine."
            )
        elif args.command == "activate":
            directory = (ARTIFACTS / args.version).resolve()
            if directory.parent != ARTIFACTS.resolve():
                raise ValueError("Invalid model version")
            scorer = Scorer(directory)
            write_json(
                ARTIFACTS / f"active-{scorer.card.get('platform', 'chess.com')}-{scorer.card['pool']}.json",
                {"version": args.version},
            )
            print("Activated for local research. This does not establish public-release validation.")
    except (ValueError, SourceError, FileNotFoundError, TimeoutError, FileExistsError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

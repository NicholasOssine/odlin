from __future__ import annotations

import argparse
import hashlib

from fairplay.features import snapshot
from fairplay.ml import MIN_REFERENCE, label
from fairplay.source import SourceError
from fairplay.storage import DATA, read_json, write_json

from .discover import SOURCES

CONTROLS_PER_CLOSURE = 5
MAX_TITLED = 300


def stable_order(names, seed):
    return sorted(names, key=lambda name: hashlib.sha256(f"{seed}:{name}".encode()).digest())


def assign(names):
    train = round(0.8 * len(names))
    return {name: "train" if index < train else "test" for index, name in enumerate(names)}


def plan_cohort(accounts, seed=42):
    groups = {"closed": {}, "control": {}, "titled": {}}
    for name, account in accounts.items():
        target, title = label(account["profile"]["status"]), account["profile"].get("title")
        if target is None or (target and title):
            continue
        group = "titled" if title else "closed" if target else "control"
        groups[group].setdefault(account["rating_band"], []).append(name)
    roles = {}
    for rating_band, names in sorted(groups["closed"].items()):
        closures = stable_order(names, f"{seed}:closed")
        controls = stable_order(groups["control"].get(rating_band, []), f"{seed}:control")
        reference, rest = controls[:MIN_REFERENCE], controls[MIN_REFERENCE:]
        if len(reference) < MIN_REFERENCE or len(rest) < len(closures):
            continue
        roles.update(dict.fromkeys(reference, "reference"))
        roles.update(assign(closures) | assign(rest[: CONTROLS_PER_CLOSURE * len(closures)]))
    titled = [name for names in groups["titled"].values() for name in names]
    roles.update(dict.fromkeys(stable_order(titled, f"{seed}:titled")[:MAX_TITLED], "titled"))
    return roles


def collection_order(roles):
    first = {"reference": 0, "titled": 1}
    return sorted(stable_order(roles, "collect"), key=lambda name: first.get(roles[name], 2))


def collect(client, roles, pool, output):
    for name in collection_order(roles):
        path = output / f"{name}.json"
        if path.exists():
            continue
        try:
            history = client.history(name, target_pool=pool)
        except SourceError as exc:
            if exc.code == "rate_limited":
                raise
            print(f"{name}: {exc}")
            continue
        write_json(path, dict(snapshot(history, pool), cohort_role=roles[name]))


def main():
    parser = argparse.ArgumentParser(description="Freeze a cohort and save a snapshot of each account")
    parser.add_argument("--platform", choices=list(SOURCES), default="chess.com")
    parser.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    args = parser.parse_args()
    name = f"{args.platform}-{args.pool}"
    cohort = DATA / f"{name}-cohort.json"
    roles = read_json(cohort)
    if not roles:
        roles = plan_cohort(read_json(DATA / f"{name}-accounts.json", {"accounts": {}})["accounts"])
        write_json(cohort, roles)
    with SOURCES[args.platform]() as client:
        collect(client, roles, args.pool, DATA / f"{name}-snapshots")


if __name__ == "__main__":
    main()

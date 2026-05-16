from __future__ import annotations

import hashlib

from fairplay.ml import MIN_REFERENCE, label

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

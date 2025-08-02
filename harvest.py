from __future__ import annotations

import json
import random
from datetime import date

import chesscom
import config
import store

STATE_PATH = config.DATA_DIR / "state" / "harvest.json"
FPV = "closed:fair_play_violations"
RNG = random.Random(42)


def load_state():
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text())
    return {
        "seeds": [],
        "seed_done": [],
        "titled_controls": [],
        "opponents": {},
        "checked": {},
        "control_cands": {},
        "positives": [],
        "controls": [],
        "downloaded": [],
        "avail": {},
    }


def save_state(s):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(s))
    tmp.replace(STATE_PATH)


def month_window():
    lo, hi = config.HARVEST_MONTHS_BACK
    today = date.today()
    out = []
    for back in range(hi, lo - 1, -1):
        y, m = today.year, today.month - back
        while m <= 0:
            y, m = y - 1, m + 12
        out.append((y, m))
    return out


def build_seeds(s):
    if s["seeds"]:
        return
    print("stage 1/6: building seed list")
    seeds = []
    for title in config.SEED_TITLED:
        obj = chesscom.titled(title)
        names = (obj or {}).get("players", [])
        RNG.shuffle(names)
        seeds += names[: config.SEED_TITLED_SAMPLE // len(config.SEED_TITLED) + 1]
        s["titled_controls"] += names[
            config.SEED_TITLED_SAMPLE : config.SEED_TITLED_SAMPLE
            + config.TITLED_CONTROL_SAMPLE // len(config.SEED_TITLED)
            + 1
        ]
    for cc in config.SEED_COUNTRIES:
        obj = chesscom.country_players(cc)
        names = (obj or {}).get("players", [])
        RNG.shuffle(names)
        seeds += names[: config.SEED_COUNTRY_SAMPLE]
    s["seeds"] = sorted(set(x.lower() for x in seeds))
    s["titled_controls"] = sorted(set(x.lower() for x in s["titled_controls"]))
    save_state(s)
    print(f"  {len(s['seeds'])} seeds, {len(s['titled_controls'])} titled controls")


def mine_opponents(s):
    todo = [x for x in s["seeds"] if x not in s["seed_done"]]
    if not todo:
        return
    window = month_window()
    print(
        f"stage 2/6: mining opponents from {len(todo)} seeds "
        f"(~{len(todo) * (1 + config.SEED_MONTHS_PER_PLAYER)} requests)"
    )
    for n, u in enumerate(todo):
        arts = store.get_archive_list(u)
        urls = {store.month_key(x): x for x in (arts or {}).get("archives", []) if store.month_key(x)}
        avail = [ym for ym in window if ym in urls]
        RNG.shuffle(avail)
        for yyyy, mm in avail[: config.SEED_MONTHS_PER_PLAYER]:
            m = store.get_month(u, yyyy, mm)
            for g in (m or {}).get("games", []):
                if not store.roughly_usable(g):
                    continue
                for side in ("white", "black"):
                    p = g.get(side) or {}
                    name = (p.get("username") or "").lower()
                    if name and name != u and name not in s["opponents"]:
                        s["opponents"][name] = p.get("rating") or 0
        s["seed_done"].append(u)
        if (n + 1) % 10 == 0 or n == len(todo) - 1:
            save_state(s)
            print(f"  seeds {n + 1}/{len(todo)} | opponent pool: {len(s['opponents'])}", flush=True)
        if len(s["opponents"]) >= 30000:
            print("  opponent pool is large enough; moving on")
            s["seed_done"] = list(s["seeds"])
            save_state(s)
            break

from __future__ import annotations

import json
import random
from datetime import date

import config

STATE_PATH = config.DATA_DIR / "state" / "harvest.json"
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

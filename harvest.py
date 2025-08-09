from __future__ import annotations

import argparse
import json
import random
import sys
import time
from datetime import date, datetime, timezone

import chesscom
import config
import store
import timeparse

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


def check_statuses(s):
    if len(s["positives"]) >= config.TARGET_POSITIVES:
        return
    pool = [u for u in s["opponents"] if u not in s["checked"]]
    by_band = {}
    for u in pool:
        by_band.setdefault(config.band_of(s["opponents"][u]), []).append(u)
    for lst in by_band.values():
        RNG.shuffle(lst)
    order = []
    while any(by_band.values()):
        for b in list(by_band):
            if by_band[b]:
                order.append(by_band[b].pop())
    budget = config.MAX_STATUS_CHECKS - len(s["checked"])
    print(
        f"stage 3/6: status-checking opponents "
        f"(budget {budget}, ~{budget * config.REQUEST_INTERVAL_S / 3600:.1f}h at current rate)"
    )
    t0 = time.time()
    for n, u in enumerate(order):
        if len(s["positives"]) >= config.TARGET_POSITIVES:
            break
        if len(s["checked"]) >= config.MAX_STATUS_CHECKS:
            print("  status-check budget exhausted")
            break
        prof = store.get_profile(u)
        status = (prof or {}).get("status", "gone")
        s["checked"][u] = status
        if status == FPV:
            s["positives"].append(u)
        elif status in ("basic", "premium"):
            lo = (prof or {}).get("last_online") or 0
            if (time.time() - lo) < config.CONTROL_ACTIVE_WITHIN_DAYS * 86400:
                s["control_cands"][u] = s["opponents"][u]
        if (n + 1) % 25 == 0:
            save_state(s)
            done = len(s["checked"])
            prev = len(s["positives"]) / max(done, 1)
            print(
                f"  checked {done} | positives {len(s['positives'])} "
                f"({prev:.1%}) | controls avail {len(s['control_cands'])} "
                f"| {(time.time() - t0) / 60:.0f} min",
                flush=True,
            )
    save_state(s)


def pick_controls(s):
    if s["controls"]:
        return
    print("stage 4/6: selecting controls matched to positive rating bands")
    want = {}
    for u in s["positives"]:
        b = config.band_of(s["opponents"].get(u, 0))
        want[b] = want.get(b, 0) + config.CONTROLS_PER_POSITIVE
    cands_by_band = {}
    for u, r in s["control_cands"].items():
        cands_by_band.setdefault(config.band_of(r), []).append(u)
    for lst in cands_by_band.values():
        RNG.shuffle(lst)
    chosen = []
    for b, k in want.items():
        got = cands_by_band.get(b, [])[:k]
        chosen += got
        cands_by_band[b] = cands_by_band.get(b, [])[k:]
    total_want = sum(want.values())
    leftovers = [u for lst in cands_by_band.values() for u in lst]
    RNG.shuffle(leftovers)
    chosen += leftovers[: max(0, total_want - len(chosen))]
    s["controls"] = sorted(set(chosen))
    save_state(s)
    print(f"  {len(s['controls'])} controls for {len(s['positives'])} positives")


def download_players(s):
    everyone = (
        [("pos", u) for u in s["positives"]]
        + [("ctl", u) for u in s["controls"]]
        + [("titled", u) for u in s["titled_controls"]]
    )
    todo = [(k, u) for k, u in everyone if u not in s["downloaded"]]
    if not todo:
        return
    est = len(todo) * 9
    print(
        f"stage 5/6: downloading archives for {len(todo)} players "
        f"(~{est} requests, ~{est * config.REQUEST_INTERVAL_S / 3600:.1f}h)"
    )
    for n, (kind, u) in enumerate(todo):
        store.get_stats(u)
        _, n_games, note = store.download_recent_games(u)
        s["avail"][u] = f"{note}:{n_games}"
        s["downloaded"].append(u)
        if (n + 1) % 10 == 0 or n == len(todo) - 1:
            save_state(s)
            print(f"  downloaded {n + 1}/{len(todo)}", flush=True)


def write_labels(s):
    print("stage 6/6: writing labels.csv + report")
    rows = []
    for kind, users, label, source in (
        ("pos", s["positives"], 1, "opponent_harvest"),
        ("ctl", s["controls"], 0, "opponent_harvest"),
        ("titled", s["titled_controls"], 0, "titled"),
    ):
        for u in users:
            note = s["avail"].get(u, "missing:0")
            n_games = int(note.split(":")[-1] or 0)
            if n_games > 0:
                rows.append(f"{u},{label},{source}")
    out = config.DATA_DIR / "labels.csv"
    out.write_text("username,label,source\n" + "\n".join(rows) + "\n")

    pos_av = [s["avail"].get(u, "missing:0") for u in s["positives"]]
    ok = sum(1 for a in pos_av if a.startswith("ok"))
    none_ = sum(1 for a in pos_av if a.startswith("no_archive_list"))
    empty = sum(1 for a in pos_av if a.startswith("empty"))
    n_checked = len(s["checked"])
    report = [
        f"harvest report — {datetime.now(timezone.utc).isoformat()}",
        f"seeds mined:            {len(s['seed_done'])}",
        f"opponent pool:          {len(s['opponents'])}",
        f"status checks:          {n_checked}",
        f"positives (closed:fpv): {len(s['positives'])} "
        f"({len(s['positives']) / max(n_checked, 1):.2%} of checked)",
        f"controls selected:      {len(s['controls'])}",
        f"titled controls:        {len(s['titled_controls'])}",
        "",
        "banned-archive availability experiment (positives):",
        f"  archives served with games: {ok}/{len(pos_av)}",
        f"  archive list missing/404:   {none_}/{len(pos_av)}",
        f"  archive list but no games:  {empty}/{len(pos_av)}",
        "",
        f"labeled players written:  {len(rows)}  -> {out}",
        "next: python features.py && python expectations.py && python train.py",
    ]
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (config.REPORTS_DIR / "harvest_report.txt").write_text("\n".join(report) + "\n")
    print("\n".join(report))


def probe(username):
    print(f"probe: {username}")
    prof = chesscom.profile(username)
    if not prof:
        sys.exit("  profile not found — is the username right?")
    print(f"  status={prof.get('status')} joined={prof.get('joined')} last_online={prof.get('last_online')}")
    st = chesscom.stats(username) or {}
    for k in ("chess_blitz", "chess_rapid"):
        last = (st.get(k) or {}).get("last") or {}
        print(f"  {k}: rating={last.get('rating')} rd={last.get('rd')}")
    arts = chesscom.archives(username) or {}
    months = arts.get("archives", [])
    print(f"  archive months: {len(months)}")
    if months:
        yyyy, mm = store.month_key(months[-1])
        m = chesscom.month(username, yyyy, mm) or {}
        games = [g for g in m.get("games", []) if store.roughly_usable(g)]
        print(f"  latest month: {len(m.get('games', []))} games, {len(games)} usable")
        if games:
            parsed = timeparse.parse_game(games[-1], username)
            if parsed:
                meta, rows = parsed
                print(
                    f"  sample game: clocks={'yes' if meta['has_clocks'] else 'NO'} "
                    f"({len(rows)} timed own moves, "
                    f"tc={meta['base']:.0f}+{meta['inc']:.0f})"
                )
            else:
                print("  sample game: could not parse (check PGN format!)")
    print("probe ok — schema looks as expected" if months else "probe done")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", metavar="USERNAME")
    ap.add_argument("--status", action="store_true")
    ap.add_argument(
        "--finalize", action="store_true", help="write labels for whatever has been collected so far"
    )
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()

    if a.probe:
        probe(a.probe)
        return
    if a.reset and STATE_PATH.exists():
        STATE_PATH.unlink()
        print("state cleared")
    s = load_state()
    if a.status:
        print(json.dumps({k: (len(v) if isinstance(v, (list, dict)) else v) for k, v in s.items()}, indent=2))
        return
    if config.CONTACT.startswith("EDIT_ME"):
        sys.exit(
            "Set your contact email in config.py (CONTACT) first — "
            "Chess.com asks that scripted clients identify themselves."
        )
    if a.finalize:
        pick_controls(s)
        download_players(s)
        write_labels(s)
        return
    build_seeds(s)
    mine_opponents(s)
    check_statuses(s)
    pick_controls(s)
    download_players(s)
    write_labels(s)


if __name__ == "__main__":
    main()

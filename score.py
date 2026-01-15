from __future__ import annotations

import argparse
import json

import config
import expectations
import features
import lightgbm as lgb
import numpy as np
import store

DISCLAIMER = (
    "statistical similarity to accounts later closed for fair-play "
    "violations; not an accusation. Unusual-but-honest players can "
    "score high."
)

GROUP_LABELS = [
    "timing behaviour",
    "rating trajectory",
    "performance pattern",
    "account profile",
    "engine similarity",
]

_TRAJ = {
    "t0_gain_30d",
    "t0_gain_90d",
    "t0_gain_last50",
    "t0_velocity_per100",
    "t0_max_jump_7d",
    "t0_volatility",
    "t0_pool_delta",
    "t0_pool_delta_conf",
    "t0_blitz_best",
    "t0_rapid_best",
}
_PERF = {
    "t0_perf_resid_50",
    "t0_perf_resid_all",
    "t0_winrate",
    "t0_upset_rate",
    "t0_best_win_delta",
    "t0_streak_max_win",
    "t0_avg_opp_delta",
    "t0_opp_timeout_rate",
    "t0_opp_resign_rate",
    "t0_my_timeout_rate",
}


def group_of(feat: str) -> str:
    if feat.startswith(("t1_", "tr_")):
        return "timing behaviour"
    if feat.startswith("en_"):
        return "engine similarity"
    if feat in _TRAJ:
        return "rating trajectory"
    if feat in _PERF:
        return "performance pattern"
    return "account profile"


def load_bundle():
    meta = json.loads((config.MODEL_DIR / "meta.json").read_text())
    booster = lgb.Booster(model_file=str(config.MODEL_DIR / "model.txt"))
    timing = expectations.load()
    return meta, booster, timing


def percentile(raw: float, band: str, meta: dict) -> float:
    arr = meta["bands"].get(band) or meta["global"]
    arr = np.asarray(arr, dtype=float)
    if arr.size == 0:
        return float("nan")
    return 100.0 * float(np.searchsorted(arr, raw, side="right")) / len(arr)


def score_username(username: str, fetch: bool = True, refresh: bool = False, with_engine: bool = False):
    meta, booster, timing = load_bundle()
    u = username.lower()

    prof = store.get_profile(u, fetch=fetch)
    if prof is None:
        return {"username": u, "error": "player not found"}
    status = prof.get("status", "")
    already_closed = status == "closed:fair_play_violations"

    feats, games_df, moves_df = features.collect_player(u, fetch=fetch, refresh_latest=refresh)
    n_usable = int(feats.get("t0_n_usable", 0)) if feats else 0
    result = {
        "username": u,
        "status": status,
        "already_closed_fair_play": already_closed,
        "games_analyzed": n_usable,
        "clock_games": int(feats.get("t1_n_clock_games", 0)) if feats else 0,
        "model_version": meta["version"],
        "disclaimer": DISCLAIMER,
    }
    if n_usable < config.MIN_USABLE_GAMES:
        result["score"] = None
        result["note"] = (
            f"insufficient data: {n_usable} usable blitz/rapid games (need {config.MIN_USABLE_GAMES})"
        )
        return result

    feats.update(expectations.residual_features(moves_df, timing))

    if with_engine:
        try:
            import engine_pass

            feats.update(engine_pass.live_features(u, fetch=False))
        except Exception as e:
            result["engine_note"] = f"engine features skipped: {e}"

    X = np.array(
        [[float(feats.get(c, np.nan)) if feats.get(c) is not None else np.nan for c in meta["features"]]]
    )
    raw = float(booster.predict(X)[0])
    band = config.band_of(feats.get("t0_rating_primary"))
    pct = percentile(raw, band, meta)

    contrib = booster.predict(X, pred_contrib=True)[0]
    groups = {}
    for f, c in zip(meta["features"], contrib[:-1]):
        groups[group_of(f)] = groups.get(group_of(f), 0.0) + float(c)
    top = sorted(zip(meta["features"], contrib[:-1]), key=lambda x: -abs(x[1]))[:3]

    conf = "low"
    if n_usable >= 80 and result["clock_games"] >= 50:
        conf = "high"
    elif n_usable >= 40 and result["clock_games"] >= 25:
        conf = "medium"

    result.update(
        {
            "score": round(pct, 1),
            "raw_model_score": round(raw, 6),
            "rating_band": band,
            "confidence": conf,
            "signals": {k: round(v, 3) for k, v in sorted(groups.items(), key=lambda x: -x[1])},
            "top_features": [
                {
                    "feature": f,
                    "logodds": round(float(c), 3),
                    "value": (
                        None if not np.isfinite(float(feats.get(f, np.nan))) else round(float(feats[f]), 4)
                    ),
                }
                for f, c in top
            ],
            "blitz_rating": feats.get("t0_blitz_rating"),
            "rapid_rating": feats.get("t0_rapid_rating"),
        }
    )
    return result


def pretty(r: dict):
    if "error" in r:
        print(f"error: {r['error']}")
        return
    print(
        f"\nplayer: {r['username']}   "
        f"blitz {r.get('blitz_rating')} · rapid {r.get('rapid_rating')} · "
        f"{r['games_analyzed']} usable games ({r['clock_games']} with clocks)"
    )
    if r.get("already_closed_fair_play"):
        print(
            "  !! this account is ALREADY closed for fair-play violations "
            "(that is the ground-truth label, no model needed)"
        )
    if r.get("score") is None:
        print(f"  {r['note']}")
        return
    print(
        f"\n  CHEATER-SIMILARITY: {r['score']:.0f} / 100"
        f"        confidence: {r['confidence']}   "
        f"(band {r['rating_band']}, model v{r['model_version']})"
    )
    print("\n  signals (model log-odds contributions; + pushes toward similar):")
    for k, v in r["signals"].items():
        arrow = "↑↑" if v > 1 else "↑" if v > 0.25 else "·" if v > -0.25 else "↓"
        print(f"    {k:<22} {v:+.2f}  {arrow}")
    print("\n  top individual features:")
    for t in r["top_features"]:
        print(f"    {t['feature']:<26} {t['logodds']:+.2f}  (value: {t['value']})")
    if r.get("engine_note"):
        print(f"\n  {r['engine_note']}")
    print(f"\n  note: {r['disclaimer']}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("username")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--engine", action="store_true")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--offline", action="store_true", help="use only data already on disk (no network)")
    a = ap.parse_args()
    r = score_username(a.username, fetch=not a.offline, refresh=a.refresh, with_engine=a.engine)
    if a.json:
        print(json.dumps(r, indent=2, default=str))
    else:
        pretty(r)


if __name__ == "__main__":
    main()

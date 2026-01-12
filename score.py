from __future__ import annotations

import json

import config
import expectations
import lightgbm as lgb
import numpy as np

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

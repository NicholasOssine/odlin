from __future__ import annotations

import config
import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor

EXP_FEATURES = [
    "ply",
    "legal_count",
    "is_capture",
    "in_check",
    "is_recapture",
    "is_only",
    "gives_check",
    "clk_frac",
    "base",
    "inc",
    "material",
    "phase",
    "own_rating",
]
MODEL_PATH = config.MODEL_DIR / "timing_expectation.joblib"

TR_KEYS = [
    "tr_mean_z",
    "tr_mean_abs_z",
    "tr_std_z",
    "tr_frac_small",
    "tr_frac_pos2",
    "tr_frac_neg2",
    "tr_slow_trivial",
    "tr_fast_hard",
    "tr_corr_z_branching",
    "tr_game_z_std",
    "tr_n_moves",
]


def _target(df):
    return np.log1p(df["spent"].to_numpy(float))


def fit(moves: pd.DataFrame):
    ctrl = moves[moves["label"] == 0]
    if len(ctrl) < 5000:
        print(f"warning: only {len(ctrl)} control moves — expectation model will be rough")
    if len(ctrl) > 1_500_000:
        ctrl = ctrl.sample(1_500_000, random_state=7)
    ctrl = ctrl.reset_index(drop=True)
    X = ctrl[EXP_FEATURES].astype(float)
    y = _target(ctrl)
    model = LGBMRegressor(
        n_estimators=400,
        learning_rate=0.07,
        num_leaves=63,
        min_child_samples=100,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        random_state=7,
        verbose=-1,
    )
    model.fit(X, y)

    resid = y - model.predict(X)
    bands = ctrl["own_rating"].map(config.band_of)
    sigmas = {}
    for b, idx in bands.groupby(bands).groups.items():
        r = resid[ctrl.index.get_indexer(idx)]
        if len(r) >= 2000:
            sigmas[b] = float(np.std(r))
    global_sigma = float(np.std(resid)) or 1.0
    bundle = {"model": model, "features": EXP_FEATURES, "sigmas": sigmas, "global_sigma": global_sigma}
    config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, MODEL_PATH)
    print(
        f"expectation model fit on {len(ctrl)} control moves; "
        f"sigma(global)={global_sigma:.3f}; saved -> {MODEL_PATH}"
    )
    return bundle


def load():
    return joblib.load(MODEL_PATH)

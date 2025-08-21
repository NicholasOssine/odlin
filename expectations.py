from __future__ import annotations

import sys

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


def add_z(mv: pd.DataFrame, bundle) -> pd.DataFrame:
    mv = mv.copy()
    X = mv[EXP_FEATURES].astype(float)
    pred = bundle["model"].predict(X)
    resid = np.log1p(mv["spent"].to_numpy(float)) - pred
    sig = (
        mv["own_rating"]
        .map(config.band_of)
        .map(bundle["sigmas"])
        .fillna(bundle["global_sigma"])
        .to_numpy(float)
    )
    mv["z"] = resid / np.maximum(sig, 1e-6)
    return mv


def residual_features(mv: pd.DataFrame, bundle) -> dict:
    out = {k: np.nan for k in TR_KEYS}
    if mv is None or mv.empty or len(mv) < 150:
        if mv is not None:
            out["tr_n_moves"] = float(len(mv))
        return out
    mv = add_z(mv, bundle)
    z = mv["z"].to_numpy(float)
    out["tr_n_moves"] = float(len(z))
    out["tr_mean_z"] = float(z.mean())
    out["tr_mean_abs_z"] = float(np.abs(z).mean())
    out["tr_std_z"] = float(z.std())
    out["tr_frac_small"] = float((np.abs(z) < 0.5).mean())
    out["tr_frac_pos2"] = float((z > 2).mean())
    out["tr_frac_neg2"] = float((z < -2).mean())
    trivial = (mv["is_only"] == 1) | (mv["is_recapture"] == 1)
    if trivial.sum() >= 25:
        out["tr_slow_trivial"] = float(mv.loc[trivial, "z"].mean())
    hard = mv["legal_count"] >= 30
    if hard.sum() >= 30:
        out["tr_fast_hard"] = float(mv.loc[hard, "z"].mean())
    nt = (~trivial) & (mv["ply"] > 16)
    if nt.sum() >= 150:
        a = mv.loc[nt, "z"].to_numpy(float)
        b = mv.loc[nt, "legal_count"].to_numpy(float)
        if a.std() > 1e-9 and b.std() > 1e-9:
            out["tr_corr_z_branching"] = float(np.corrcoef(a, b)[0, 1])
    gz = mv.groupby("game_uid")["z"].mean()
    if len(gz) >= 8:
        out["tr_game_z_std"] = float(gz.std())
    return out


def main():
    moves_path = config.FEATURES_DIR / "moves.csv.gz"
    players_path = config.FEATURES_DIR / "players.csv"
    if not moves_path.exists() or not players_path.exists():
        sys.exit("run features.py first")
    print("loading moves...")
    moves = pd.read_csv(moves_path)
    if moves.empty:
        sys.exit("no move rows — nothing to fit")
    bundle = fit(moves)

    rows = []
    for u, mv in moves.groupby("username"):
        d = residual_features(mv, bundle)
        d["username"] = u
        rows.append(d)
    out = pd.DataFrame(rows)
    out.to_csv(config.FEATURES_DIR / "timing_resid.csv", index=False)
    print(f"wrote {config.FEATURES_DIR}/timing_resid.csv ({len(out)} players)")


if __name__ == "__main__":
    main()

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

import config
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split

MODEL_PATH = config.MODEL_DIR / "model.txt"
META_PATH = config.MODEL_DIR / "meta.json"


def load_table(with_engine: bool, min_games: int):
    players = pd.read_csv(config.FEATURES_DIR / "players.csv")
    tr_path = config.FEATURES_DIR / "timing_resid.csv"
    if tr_path.exists():
        players = players.merge(pd.read_csv(tr_path), on="username", how="left")
    en_path = config.FEATURES_DIR / "engine_players.csv"
    if with_engine and en_path.exists():
        players = players.merge(pd.read_csv(en_path), on="username", how="left")
    elif with_engine:
        print("warning: --with-engine set but engine_players.csv not found; skipping")

    before = len(players)
    players = players[players["t0_n_usable"] >= min_games].reset_index(drop=True)
    print(f"{len(players)} players usable ({before - len(players)} dropped below {min_games} games)")
    feats = sorted(
        c
        for c in players.columns
        if c.startswith(config_prefixes(with_engine)) and pd.api.types.is_numeric_dtype(players[c])
    )
    return players, feats


def config_prefixes(with_engine):
    return ("t0_", "t1_", "tr_", "en_") if with_engine else ("t0_", "t1_", "tr_")


def recall_at_fpr(y, s, fpr):
    ctrl = s[y == 0]
    if len(ctrl) < 1 / max(fpr, 1e-9):
        return np.nan
    thresh = np.quantile(ctrl, 1 - fpr)
    return float((s[y == 1] >= thresh).mean())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-engine", action="store_true")
    a = ap.parse_args()

    min_games = config.MIN_USABLE_GAMES
    df, feats = load_table(a.with_engine, min_games)
    n_pos = int(df["label"].sum())
    if n_pos < 5 or len(df) - n_pos < 10:
        raise SystemExit(f"not enough data to train ({n_pos} positives, {len(df) - n_pos} controls)")
    print(f"training on {len(df)} players ({n_pos} positives), {len(feats)} features")

    X, y = df[feats].astype(float), df["label"].to_numpy()
    idx = np.arange(len(df))
    tr_idx, tmp_idx = train_test_split(idx, test_size=0.30, stratify=y, random_state=7)
    va_idx, te_idx = train_test_split(tmp_idx, test_size=0.50, stratify=y[tmp_idx], random_state=7)

    model = lgb.LGBMClassifier(
        objective="binary",
        n_estimators=3000,
        learning_rate=0.03,
        num_leaves=15,
        min_child_samples=25,
        subsample=0.9,
        subsample_freq=1,
        colsample_bytree=0.8,
        reg_lambda=5.0,
        scale_pos_weight=(len(y) - n_pos) / max(n_pos, 1),
        random_state=7,
        verbose=-1,
    )
    model.fit(
        X.iloc[tr_idx],
        y[tr_idx],
        eval_set=[(X.iloc[va_idx], y[va_idx])],
        eval_metric="average_precision",
        callbacks=[lgb.early_stopping(150, verbose=False)],
    )

    s_te = model.predict_proba(X.iloc[te_idx])[:, 1]
    y_te = y[te_idx]
    metrics = {
        "roc_auc": float(roc_auc_score(y_te, s_te)),
        "pr_auc": float(average_precision_score(y_te, s_te)),
        "brier": float(brier_score_loss(y_te, s_te)),
        "recall_at_fpr_1pct": recall_at_fpr(y_te, s_te, 0.01),
        "recall_at_fpr_2pct": recall_at_fpr(y_te, s_te, 0.02),
        "recall_at_fpr_5pct": recall_at_fpr(y_te, s_te, 0.05),
        "n_test": int(len(te_idx)),
        "n_test_pos": int(y_te.sum()),
    }

    rng = np.random.default_rng(7)
    aucs = []
    for _ in range(200):
        bi = rng.integers(0, len(y_te), len(y_te))
        if len(set(y_te[bi])) == 2:
            aucs.append(roc_auc_score(y_te[bi], s_te[bi]))
    if aucs:
        metrics["roc_auc_ci90"] = [float(np.percentile(aucs, 5)), float(np.percentile(aucs, 95))]

    bands_te = df.iloc[te_idx]["t0_rating_primary"].map(config.band_of)
    per_band = {}
    for b in sorted(bands_te.unique()):
        m = (bands_te == b).to_numpy()
        if y_te[m].sum() >= 5 and (1 - y_te[m]).sum() >= 15:
            per_band[b] = float(roc_auc_score(y_te[m], s_te[m]))

    ho_idx = np.concatenate([va_idx, te_idx])
    ho = df.iloc[ho_idx]
    s_ho = model.predict_proba(X.iloc[ho_idx])[:, 1]
    ctrl_mask = (ho["label"] == 0).to_numpy()
    ctrl_scores = s_ho[ctrl_mask]
    ctrl_bands = ho[ctrl_mask]["t0_rating_primary"].map(config.band_of)
    band_maps = {}
    for b in sorted(set(ctrl_bands)):
        arr = np.sort(ctrl_scores[(ctrl_bands == b).to_numpy()])
        if len(arr) >= config.MIN_BAND_CONTROLS:
            band_maps[b] = [round(float(x), 6) for x in arr]
    global_map = [round(float(x), 6) for x in np.sort(ctrl_scores)]

    titled = df[df["source"] == "titled"]
    titled_note = {}
    if len(titled):
        s_t = model.predict_proba(titled[feats].astype(float))[:, 1]
        pct = np.searchsorted(np.array(global_map), s_t, side="right") / max(len(global_map), 1)
        titled_note = {
            "n": int(len(titled)),
            "mean_pct": float(np.mean(pct) * 100),
            "max_pct": float(np.max(pct) * 100),
            "n_above_90": int((pct * 100 > 90).sum()),
        }

    config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    model.booster_.save_model(str(MODEL_PATH))
    meta = {
        "version": config.MODEL_VERSION,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "features": feats,
        "with_engine": a.with_engine,
        "min_games": config.MIN_USABLE_GAMES,
        "band_feature": "t0_rating_primary",
        "bands": band_maps,
        "global": global_map,
        "metrics": metrics,
        "per_band_auc": per_band,
        "titled_suite": titled_note,
        "n_train_players": int(len(df)),
    }
    META_PATH.write_text(json.dumps(meta))

    imp = sorted(zip(feats, model.booster_.feature_importance("gain")), key=lambda x: -x[1])[:25]
    lines = [
        f"train report — {meta['trained_at']}",
        f"players={len(df)} positives={n_pos} features={len(feats)} best_iter={model.best_iteration_}",
        "",
        "test metrics:",
    ]
    lines += [f"  {k}: {v}" for k, v in metrics.items()]
    lines += ["", "per-band test AUC:"] + [f"  {b}: {v:.3f}" for b, v in per_band.items()]
    if titled_note:
        lines += ["", f"titled hard-negative suite: {titled_note}"]
    lines += ["", "top features (gain):"] + [f"  {k}: {v:.0f}" for k, v in imp]
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (config.REPORTS_DIR / "train_report.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nmodel saved -> {MODEL_PATH}\nSMOKE_AUC={metrics['roc_auc']:.4f}")


if __name__ == "__main__":
    main()

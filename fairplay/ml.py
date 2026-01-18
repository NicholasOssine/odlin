from __future__ import annotations

import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from .features import CONTEXT, FEATURE_VERSION, FEATURES, RESIDUAL_FEATURES, score_eligibility

MIN_REFERENCE = 100


def band(rating):
    return int(float(rating) // 400) * 400


def percentile(margin, reference):
    reference = np.asarray(reference)
    if not len(reference):
        raise ValueError("A nonempty independent reference cohort is required")
    return float(100 * (np.sum(reference < margin) + 0.5 * np.sum(reference == margin)) / len(reference))


def label(snap):
    if snap.get("source_status") == "closed:fair_play_violations":
        return 1
    if snap.get("source_status") in {"basic", "premium", "mod", "staff"}:
        return 0
    return None


def moves_for(snaps):
    return [m for s in snaps for g in s["games"] for m in g["moves"] if m["eligible"]]


def context_matrix(moves):
    return np.array([[m[k] for k in CONTEXT] for m in moves], dtype=float)


def residual_features(snap, norm, scale):
    features = dict(snap["features"])
    means, residuals = [], []
    all_moves = moves_for([snap])
    if all_moves:
        predictions = norm.predict(context_matrix(all_moves), num_threads=2)
        values = (np.log1p([m["seconds"] for m in all_moves]) - predictions) / scale
        residuals = values.tolist()
        offset = 0
        for game in snap["games"]:
            count = sum(m["eligible"] for m in game["moves"])
            if count:
                means.append(float(np.mean(values[offset : offset + count])))
                offset += count
    if residuals:
        r = np.array(residuals)
        values = [
            np.mean(r),
            np.mean(abs(r)),
            np.std(r),
            np.quantile(r, 0.1),
            np.quantile(r, 0.9),
            np.mean(abs(r) > 2),
            np.std(means),
            np.mean(sorted(map(abs, means))[-3:]),
        ]
        features.update({k: float(v) for k, v in zip(RESIDUAL_FEATURES, values)})
    return features


def matrix(features):
    return np.array(
        [[row.get(k) if row.get(k) is not None else np.nan for k in FEATURES] for row in features],
        dtype=float,
    )


def summary_metrics(y, margins, thresholds=None):
    y, margins = np.array(y), np.array(margins)
    result = {"accounts": len(y), "positive_proxies": int(y.sum()), "unmarked_controls": int((y == 0).sum())}
    if len(set(y)) == 2:
        result.update(
            pr_auc=float(average_precision_score(y, margins)), roc_auc=float(roc_auc_score(y, margins))
        )
        rng, samples = np.random.default_rng(42), []
        for _ in range(200):
            ix = rng.integers(0, len(y), len(y))
            if len(set(y[ix])) == 2:
                samples.append(roc_auc_score(y[ix], margins[ix]))
        result["roc_auc_bootstrap_95"] = np.quantile(samples, [0.025, 0.975]).tolist()
    if thresholds:
        result["operating_points"] = {}
        for target, threshold in thresholds.items():
            flagged = margins > threshold
            result["operating_points"][target] = {
                "threshold": threshold,
                "recall": float(np.mean(flagged[y == 1])) if np.any(y == 1) else None,
                "unmarked_flag_rate": float(np.mean(flagged[y == 0])) if np.any(y == 0) else None,
            }
    return result


def partition(snaps, seed=42, temporal=None):
    ids = [s["account_id"] for s in snaps]
    if len(ids) != len(set(ids)):
        raise ValueError(
            "Use one snapshot per account and pool. Duplicate account identities would leak across splits."
        )
    if temporal:
        a, b, c = temporal
        parts = {"train": [], "validation": [], "reference": [], "test": []}
        for s in snaps:
            t = s["feature_cutoff_at"]
            key = "train" if t < a else "validation" if t < b else "reference" if t < c else "test"
            parts[key].append(s)
    else:
        train, rest = train_test_split(
            snaps, train_size=0.5, stratify=[label(s) for s in snaps], random_state=seed
        )
        validation, rest = train_test_split(
            rest, train_size=0.3, stratify=[label(s) for s in rest], random_state=seed
        )
        reference, test = train_test_split(
            rest, train_size=3 / 7, stratify=[label(s) for s in rest], random_state=seed
        )
        parts = dict(train=train, validation=validation, reference=reference, test=test)
    owners, shared = {}, set()
    for name, rows in parts.items():
        for row in rows:
            for game in row["games"]:
                gid = game["id"]
                if gid in owners and owners[gid] != name:
                    shared.add(gid)
                owners[gid] = name
    if shared:
        raise ValueError(
            f"{len(shared)} games cross account partitions. Remove overlapping account examples and rebuild the dataset."
        )
    return parts


def train(snaps, output: Path, pool="rapid", temporal=None):
    eligible = [
        s
        for s in snaps
        if s["pool"] == pool
        and s.get("feature_version") == FEATURE_VERSION
        and label(s) is not None
        and score_eligibility(s)
    ]
    titled = [s for s in eligible if s.get("title")]
    eligible = [s for s in eligible if not s.get("title")]
    if sum(label(s) == 1 for s in eligible) < 30 or sum(label(s) == 0 for s in eligible) < 200:
        raise ValueError(
            "Need at least 30 eligible positive-proxy accounts and 200 unmarked controls (excluding titled accounts). These are engineering minima, not a quality guarantee."
        )
    if any(s.get("synthetic") for s in eligible):
        raise ValueError("Synthetic data cannot produce a real-account scoring artifact.")
    parts = partition(eligible, temporal=temporal)
    for key, rows in parts.items():
        if len({label(s) for s in rows}) != 2:
            raise ValueError(
                f"{key} requires both label classes; adjust cohort collection or temporal boundaries."
            )
    controls = [s for s in parts["train"] if label(s) == 0]
    norm_rows, classifier_controls = train_test_split(controls, train_size=0.3, random_state=42)
    norm_fit, norm_cal = train_test_split(norm_rows, test_size=0.25, random_state=42)
    train_rows = classifier_controls + [s for s in parts["train"] if label(s) == 1]
    game_owners = {}
    for cohort, accounts in {
        "norm_fit": norm_fit,
        "norm_scale": norm_cal,
        "train": train_rows,
        "validation": parts["validation"],
        "reference": parts["reference"],
        "test": parts["test"],
        "titled": titled,
    }.items():
        for account in accounts:
            for game in account["games"]:
                if game["id"] in game_owners and game_owners[game["id"]] != cohort:
                    raise ValueError(
                        "Shared games cross timing-norm, classifier, or titled cohorts. Remove overlapping account examples before training."
                    )
                game_owners[game["id"]] = cohort
    fit_moves, cal_moves = moves_for(norm_fit), moves_for(norm_cal)
    if min(len(fit_moves), len(cal_moves)) < 100:
        raise ValueError("Insufficient independent control moves for timing normalization.")
    norm = lgb.LGBMRegressor(
        n_estimators=70, num_leaves=7, min_child_samples=40, n_jobs=2, verbosity=-1, random_state=42
    )
    norm.fit(context_matrix(fit_moves), np.log1p([m["seconds"] for m in fit_moves]))
    norm_booster = norm.booster_
    scale = max(
        0.15,
        float(
            np.std(
                np.log1p([m["seconds"] for m in cal_moves])
                - norm_booster.predict(context_matrix(cal_moves), num_threads=2)
            )
        ),
    )
    rows = {"train": train_rows, **{k: v for k, v in parts.items() if k != "train"}, "titled": titled}
    xs = {k: matrix([residual_features(s, norm_booster, scale) for s in v]) for k, v in rows.items() if v}
    ys = {k: np.array([label(s) for s in v]) for k, v in rows.items()}
    imputer = SimpleImputer(strategy="constant", fill_value=0, keep_empty_features=True)
    scaler = StandardScaler()
    x_train = scaler.fit_transform(imputer.fit_transform(xs["train"]))
    logistic = LogisticRegression(C=0.2, class_weight="balanced", max_iter=500, random_state=42)
    fit_start = time.perf_counter()
    logistic.fit(x_train, ys["train"])
    logistic_seconds = time.perf_counter() - fit_start
    fit_start = time.perf_counter()
    boost = lgb.LGBMClassifier(
        n_estimators=150,
        num_leaves=7,
        max_depth=3,
        min_child_samples=20,
        reg_lambda=5,
        class_weight="balanced",
        n_jobs=2,
        verbosity=-1,
        random_state=42,
    )
    boost.fit(
        xs["train"],
        ys["train"],
        eval_set=[(xs["validation"], ys["validation"])],
        callbacks=[lgb.early_stopping(15, verbose=False)],
    )
    boost_seconds = time.perf_counter() - fit_start
    predictions = {
        "logistic": {
            k: logistic.decision_function(scaler.transform(imputer.transform(x))) for k, x in xs.items()
        },
        "lightgbm": {k: boost.booster_.predict(x, raw_score=True, num_threads=2) for k, x in xs.items()},
    }
    winner = max(
        predictions, key=lambda k: average_precision_score(ys["validation"], predictions[k]["validation"])
    )
    pred = predictions[winner]
    return winner, pred

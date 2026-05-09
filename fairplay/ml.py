from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

import lightgbm as lgb
import numpy as np
from scipy.stats import beta
from scipy.stats import beta as beta_distribution
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from .engine_features import analyze_snapshot as analyze_engine_snapshot
from .engine_features import open_engine
from .features import (
    CONTEXT,
    FEATURE_VERSION,
    FEATURES,
    GAME_FEATURES,
    GAME_PHRASES,
    GAME_RESIDUALS,
    GROUPS,
    RESIDUAL_FEATURES,
    game_eligibility,
    game_features,
    score_eligibility,
)
from .storage import ARTIFACTS, read_json, write_json

BAND_WIDTH = 400

MIN_REFERENCE = 100
REFERENCE_COVERAGE = 0.90
CLOSED = "closed:fair_play_violations"
OPEN = {"basic", "premium", "mod", "staff"}
SMOOTH_KNOTS = np.round(np.arange(0.5, 100, 0.5), 1)
SMOOTH_LEVELS = np.concatenate([[0.0], SMOOTH_KNOTS, [100.0]])
PERCENTILE_ESTIMATOR = "harrell_davis"
MIN_GAME_REFERENCE = 500
MAX_GAME_REFERENCE = 4000

MODEL_JOBS = max(1, min(8, (os.cpu_count() or 2) - 1))


def validated_rating_bands(metrics):
    supported = []
    for key, values in (metrics or {}).items():
        lower = values.get("roc_auc_bootstrap_95", [0])[0]
        if (
            values.get("positive_proxies", 0) >= 4
            and values.get("unmarked_controls", 0) >= 20
            and lower > 0.5
        ):
            supported.append(int(key))
    return sorted(supported)


def band(rating):
    return int(float(rating) // BAND_WIDTH) * BAND_WIDTH


def band_population(rows):
    counts = Counter(
        band(row["features"]["rating"]) for row in rows if label(row) == 0 and not row.get("title")
    )
    total = sum(counts.values())
    return {value: count / total for value, count in counts.items()} if total else {}


def reference_coverage(ratings, reference_counts):
    counts = Counter(band(rating) for rating in ratings)
    covered = sum(
        count for value, count in counts.items() if reference_counts.get(str(value), 0) >= MIN_REFERENCE
    )
    return covered / sum(counts.values()) if counts else 0


@lru_cache(maxsize=256)
def harrell_davis_curve(reference):
    values = np.sort(np.asarray(reference, dtype=float))
    n = len(values)
    probabilities = SMOOTH_KNOTS / 100
    edges = beta_distribution.cdf(
        np.arange(n + 1)[:, None] / n, (n + 1) * probabilities, (n + 1) * (1 - probabilities)
    )
    return np.concatenate([[values[0]], values @ np.diff(edges, axis=0), [values[-1]]])


def percentile(margin, reference):
    if len(reference) > 2 and min(reference) != max(reference):
        return float(np.interp(margin, reference_curve(tuple(map(float, reference))), SMOOTH_LEVELS))
    return midrank(margin, reference)


def reference_threshold(reference, tail, estimator=PERCENTILE_ESTIMATOR):
    values = np.asarray(reference, dtype=float)
    if estimator == "harrell_davis" and len(values) > 2:
        return float(np.interp(tail * 100, SMOOTH_LEVELS, harrell_davis_curve(tuple(map(float, values)))))
    return float(np.quantile(values, tail, method="higher"))


def percentile_interval(margin, reference):
    reference = np.asarray(reference)
    n = len(reference)
    if not n:
        raise ValueError("A nonempty independent reference cohort is required")
    successes = float(np.sum(reference < margin) + 0.5 * np.sum(reference == margin))
    z = 1.959963984540054
    center = (successes + z * z / 2) / (n + z * z)
    half = z * np.sqrt(successes * (n - successes) / n + z * z / 4) / (n + z * z)
    return [round(100 * max(0, center - half), 1), round(100 * min(1, center + half), 1)]


def reference_spread(margin, reference, bins=22):
    counts, edges = np.histogram(np.asarray(reference, dtype=float), bins=bins)
    return {
        "counts": counts.tolist(),
        "min": float(edges[0]),
        "max": float(edges[-1]),
        "margin": float(margin),
    }


def peer_percentile(value, reference):
    if value is None or not np.isfinite(value) or len(reference) < 20:
        return None
    return round(midrank(float(value), reference), 1)


def label(source_status):
    return 1 if source_status == CLOSED else 0 if source_status in OPEN else None


@lru_cache(maxsize=256)
def reference_curve(reference):
    values = np.sort(np.asarray(reference, dtype=float))
    n = len(values)
    probabilities = SMOOTH_KNOTS / 100
    edges = beta.cdf(np.arange(n + 1)[:, None] / n, (n + 1) * probabilities, (n + 1) * (1 - probabilities))
    return np.concatenate([[values[0]], values @ np.diff(edges, axis=0), [values[-1]]])


def midrank(value, reference):
    reference = np.asarray(reference, dtype=float)
    return float(100 * (np.sum(reference < value) + 0.5 * np.sum(reference == value)) / len(reference))


def moves_for(snaps):
    return [m for s in snaps for g in s["games"] for m in g["moves"] if m["eligible"]]


def context_matrix(moves):
    return np.array([[m[k] for k in CONTEXT] for m in moves], dtype=float)


def game_residuals(snap, norm, scale):
    all_moves = moves_for([snap])
    if not all_moves:
        return [], []
    predictions = norm.predict(context_matrix(all_moves), num_threads=MODEL_JOBS)
    values = (np.log1p([m["seconds"] for m in all_moves]) - predictions) / scale
    means, offset = [], 0
    for game in snap["games"]:
        count = sum(m["eligible"] for m in game["moves"])
        means.append(float(np.mean(values[offset : offset + count])) if count else None)
        offset += count
    return values.tolist(), means


def game_matrix(rows):
    return np.array(
        [[row.get(k) if row.get(k) is not None else np.nan for k in GAME_FEATURES] for row in rows],
        dtype=float,
    )


def game_residual_features(game, norm, scale):
    features = game_features(game)
    features.update({name: None for name in GAME_RESIDUALS})
    moves = [m for m in game["moves"] if m["eligible"]]
    if moves:
        values = (
            np.log1p([m["seconds"] for m in moves])
            - norm.predict(context_matrix(moves), num_threads=MODEL_JOBS)
        ) / scale
        features.update(
            {
                name: float(v)
                for name, v in zip(
                    GAME_RESIDUALS,
                    [
                        np.mean(values),
                        np.mean(abs(values)),
                        np.std(values),
                        np.quantile(values, 0.9),
                        np.mean(abs(values) > 2),
                    ],
                )
            }
        )
    return features


def game_rows(snaps, norm, scale):
    rows, labels = [], []
    for snap in snaps:
        outcome = label(snap)
        for game in snap["games"]:
            if game_eligibility(game):
                rows.append(game_residual_features(game, norm, scale))
                labels.append(outcome)
    return rows, np.array(labels)


def residual_features(snap, norm, scale):
    features = dict(snap["features"])
    residuals, per_game = game_residuals(snap, norm, scale)
    means = [m for m in per_game if m is not None]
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
            positives, controls = flagged[y == 1], flagged[y == 0]

            def wilson(values):
                if not len(values):
                    return None
                n, successes, z = len(values), int(np.sum(values)), 1.959963984540054
                center = (successes + z * z / 2) / (n + z * z)
                half = z * np.sqrt(successes * (n - successes) / n + z * z / 4) / (n + z * z)
                return [float(max(0, center - half)), float(min(1, center + half))]

            tp, fp = int(np.sum(positives)), int(np.sum(controls))
            fn, tn = len(positives) - tp, len(controls) - fp
            sensitivity = float(tp / len(positives)) if len(positives) else None
            specificity = float(tn / len(controls)) if len(controls) else None
            precision = float(tp / (tp + fp)) if tp + fp else None
            npv = float(tn / (tn + fn)) if tn + fn else None
            result["operating_points"][target] = {
                "threshold": threshold,
                "recall": sensitivity,
                "sensitivity": sensitivity,
                "recall_wilson_95": wilson(positives),
                "specificity": specificity,
                "specificity_wilson_95": wilson(~controls),
                "precision": precision,
                "negative_predictive_value": npv,
                "balanced_accuracy": float((sensitivity + specificity) / 2)
                if sensitivity is not None and specificity is not None
                else None,
                "unmarked_flag_rate": float(np.mean(controls)) if len(controls) else None,
                "unmarked_flag_rate_wilson_95": wilson(controls),
            }
    return result


def partition(snaps, seed=42, temporal=None):
    ids = [s["account_id"] for s in snaps]
    if len(ids) != len(set(ids)):
        raise ValueError(
            "Use one snapshot per account and pool. Duplicate account identities would leak across splits."
        )
    planned = [s.get("cohort_role") for s in snaps]
    if all(role in {"train", "validation", "reference", "test"} for role in planned):
        parts = {
            name: [s for s in snaps if s["cohort_role"] == name]
            for name in ["train", "validation", "reference", "test"]
        }
    elif any(planned):
        raise ValueError(
            "Cohort roles must be present and valid for every eligible account, or absent for every account."
        )
    elif temporal:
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


def train(snaps, output: Path, pool="rapid", temporal=None, platform="chess.com", window_games=None):
    started = time.perf_counter()
    eligible = [
        s
        for s in snaps
        if s["pool"] == pool
        and s.get("platform", "chess.com") == platform
        and s.get("feature_version") == FEATURE_VERSION
        and label(s) is not None
        and score_eligibility(s)
    ]
    titled_all = sorted(
        [s for s in eligible if s.get("title")],
        key=lambda s: hashlib.sha256(f"titled-split:{s['account_id']}".encode()).digest(),
    )
    titled_cut = int(len(titled_all) * 0.4)
    titled_selection, titled = titled_all[:titled_cut], titled_all[titled_cut:]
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
        "titled_selection": titled_selection,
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
        n_estimators=70, num_leaves=7, min_child_samples=40, n_jobs=MODEL_JOBS, verbosity=-1, random_state=42
    )
    norm.fit(context_matrix(fit_moves), np.log1p([m["seconds"] for m in fit_moves]))
    norm_booster = norm.booster_
    scale = max(
        0.15,
        float(
            np.std(
                np.log1p([m["seconds"] for m in cal_moves])
                - norm_booster.predict(context_matrix(cal_moves), num_threads=MODEL_JOBS)
            )
        ),
    )
    rows = {
        "train": train_rows,
        **{k: v for k, v in parts.items() if k != "train"},
        "titled_selection": titled_selection,
        "titled": titled,
    }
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
    reference = {}
    for s, margin in zip(rows["reference"], pred["reference"]):
        if label(s) == 0:
            reference.setdefault(str(band(s["features"]["rating"])), []).append(float(margin))
    ref_controls = pred["reference"][ys["reference"] == 0]
    thresholds = {
        str(rate): float(np.quantile(ref_controls, 1 - rate, method="higher")) for rate in [0.01, 0.02, 0.05]
    }
    per_band = {}
    for rating_band in sorted({band(s["features"]["rating"]) for s in rows["test"]}):
        ix = np.array([band(s["features"]["rating"]) == rating_band for s in rows["test"]])
        per_band[str(rating_band)] = summary_metrics(ys["test"][ix], pred["test"][ix], thresholds)
    ablations = {}
    for name, columns in {
        "account_results_only": list(range(11)),
        "raw_timing_only": list(range(11, 23)),
        "no_timing_residuals": list(range(23)),
    }.items():
        candidate = LogisticRegression(C=0.2, class_weight="balanced", max_iter=500)
        candidate.fit(x_train[:, columns], ys["train"])
        p = candidate.decision_function(scaler.transform(imputer.transform(xs["test"]))[:, columns])
        ablations[name] = summary_metrics(ys["test"], p)
    game_train, game_train_y = game_rows(rows["train"], norm_booster, scale)
    game_validation, game_validation_y = game_rows(parts["validation"], norm_booster, scale)
    game_reference_rows, game_reference_y = game_rows(parts["reference"], norm_booster, scale)
    game_test, game_test_y = game_rows(parts["test"], norm_booster, scale)
    game_card = None
    if len(set(game_train_y)) == 2 and len(set(game_validation_y)) == 2 and len(game_train) >= 500:
        game_model = lgb.LGBMClassifier(
            n_estimators=200,
            num_leaves=7,
            max_depth=3,
            min_child_samples=40,
            reg_lambda=5,
            class_weight="balanced",
            n_jobs=MODEL_JOBS,
            verbosity=-1,
            random_state=42,
        )
        game_model.fit(
            game_matrix(game_train),
            game_train_y,
            eval_set=[(game_matrix(game_validation), game_validation_y)],
            callbacks=[lgb.early_stopping(20, verbose=False)],
        )
        game_booster = game_model.booster_
        reference_margins = game_booster.predict(
            game_matrix(game_reference_rows), raw_score=True, num_threads=MODEL_JOBS
        )[game_reference_y == 0]
        if len(reference_margins) > MAX_GAME_REFERENCE:
            reference_margins = reference_margins[
                np.linspace(0, len(reference_margins) - 1, MAX_GAME_REFERENCE).astype(int)
            ]
        game_test_margins = game_booster.predict(
            game_matrix(game_test), raw_score=True, num_threads=MODEL_JOBS
        )
        game_card = {
            "reference": [float(m) for m in reference_margins],
            "minimum_reference": MIN_GAME_REFERENCE,
            "training_games": len(game_train),
            "validation": summary_metrics(
                game_validation_y,
                game_booster.predict(game_matrix(game_validation), raw_score=True, num_threads=MODEL_JOBS),
            ),
            "test": summary_metrics(game_test_y, game_test_margins),
            "label_basis": "every game inherits its account's public status; individual games are not labelled",
        }
    output.mkdir(parents=True, exist_ok=False)
    if game_card:
        game_booster.save_model(str(output / "game-classifier.txt"))
    norm_booster.save_model(str(output / "norm.txt"))
    if winner.startswith("lightgbm"):
        boost.booster_.save_model(str(output / "classifier.txt"))
    else:
        write_json(
            output / "logistic.json",
            {
                "mean": scaler.mean_.tolist(),
                "scale": scaler.scale_.tolist(),
                "coef": logistic.coef_[0].tolist(),
                "intercept": float(logistic.intercept_[0]),
            },
        )
    manifest = {k: [s["account_id"] for s in v] for k, v in rows.items()}
    manifest["norm_fit"], manifest["norm_scale"] = (
        [s["account_id"] for s in norm_fit],
        [s["account_id"] for s in norm_cal],
    )
    write_json(output / "splits.json", manifest)
    data_hash = hashlib.sha256(json.dumps(snaps, sort_keys=True).encode()).hexdigest()
    card = {
        "version": output.name,
        "feature_version": FEATURE_VERSION,
        "pool": pool,
        "platform": platform,
        "game_model": game_card,
        "classifier": winner,
        "norm_scale": scale,
        "reference": reference,
        "minimum_reference": MIN_REFERENCE,
        "percentile_estimator": PERCENTILE_ESTIMATOR,
        "training_accounts": manifest["train"]
        + manifest["norm_fit"]
        + manifest["norm_scale"]
        + manifest["validation"]
        + manifest["reference"]
        + manifest["test"]
        + manifest["titled"],
        "created_at": time.time(),
        "label_basis": "Chess.com public fair-play closure vs unmarked controls",
        "score_semantics": "held_out_unmarked_reference_percentile",
        "synthetic": False,
        "validation": {k: summary_metrics(ys["validation"], v["validation"]) for k, v in predictions.items()},
        "test": summary_metrics(ys["test"], pred["test"], thresholds),
        "test_by_rating_band": per_band,
        "ablations_on_test": ablations,
        "titled_stress_test": summary_metrics(ys["titled"], pred["titled"], thresholds) if titled else None,
        "timing_seconds": {
            "logistic_fit": logistic_seconds,
            "boosted_fit": boost_seconds,
            "complete_from_snapshots": time.perf_counter() - started,
        },
        "dataset_sha256": data_hash,
        "split_method": "temporal" if temporal else "stratified_account_retrospective",
        "limitations": [
            "Unmarked controls are not verified clean; observed flag rates are not true false-positive rates.",
            "Independent reference bands below 100 accounts abstain; extreme tails need much larger samples.",
            "This artifact is a research candidate, not validated for public accusations or in-game alerts.",
            "Timing residuals use a global held-out residual scale; conditional variance refinement is future work.",
        ],
    }
    card["window_games"] = window_games or 50
    write_json(output / "model-card.json", card)
    return card


class Scorer:
    def __init__(self, directory: Path):
        self.card = read_json(directory / "model-card.json")
        if not self.card or self.card.get("synthetic") or self.card["feature_version"] != FEATURE_VERSION:
            raise ValueError("Invalid or incompatible scoring artifact")
        self.norm = lgb.Booster(model_file=str(directory / "norm.txt"))
        self.boost = (
            lgb.Booster(model_file=str(directory / "classifier.txt"))
            if self.card["classifier"].startswith("lightgbm")
            else None
        )
        self.logistic = read_json(directory / "logistic.json") if not self.boost else None
        self.game_card = self.card.get("game_model")
        self.game = (
            lgb.Booster(model_file=str(directory / "game-classifier.txt"))
            if self.game_card and (directory / "game-classifier.txt").exists()
            else None
        )
        self.platform = self.card.get("platform", "chess.com")
        self.pool = self.card["pool"]
        self.requires_engine = bool(self.card.get("requires_engine")) and self.card["classifier"] not in {
            "account_results_only",
            "raw_timing_only",
            "no_timing_residuals",
        }
        self.estimator = self.card.get("percentile_estimator", "midrank")

    def score(self, snap):
        result = {
            "score": None,
            "state": "insufficient_data",
            "model_version": self.card["version"],
            "reference_count": 0,
            "contributions": [],
            "groups": [],
        }
        if not score_eligibility(snap):
            return result
        if snap["pool"] != self.pool or snap.get("platform", "chess.com") != self.platform:
            return dict(result, state="unsupported_pool")
        if snap["account_id"] in self.card["training_accounts"]:
            return dict(result, state="research_cohort_account")
        rating_band = band(snap["features"]["rating"])
        supported = self.card.get("validated_rating_bands")
        if supported is None:
            supported = validated_rating_bands(self.card.get("test_by_rating_band"))
        if rating_band not in supported:
            return dict(result, state="unvalidated_rating_band", rating_band=[rating_band, rating_band + 399])
        reference = self.card["reference"].get(str(rating_band), [])
        result.update(rating_band=[rating_band, rating_band + 399], reference_count=len(reference))
        if len(reference) < self.card["minimum_reference"]:
            return dict(result, state="insufficient_reference")
        if self.requires_engine:
            try:
                with open_engine() as engine:
                    engine_data = analyze_engine_snapshot(snap, engine)
            except FileNotFoundError:
                return dict(result, state="engine_unavailable")
            snap = dict(snap, features=dict(snap["features"]))
            snap["features"].update(engine_data["features"])
            result["engine_positions"] = len(engine_data["positions"])
        row = residual_features(snap, self.norm, self.card["norm_scale"])
        x = matrix([row])
        if self.boost:
            contributions = self.boost.predict(x, pred_contrib=True, num_threads=MODEL_JOBS)[0]
            margin = float(sum(contributions))
        else:
            m = self.logistic
            normalized = (np.nan_to_num(x[0]) - m["mean"]) / m["scale"]
            contributions = np.r_[normalized * m["coef"], m["intercept"]]
            margin = float(sum(contributions))
        groups = {}
        for name, contribution in zip(FEATURES, contributions[:-1]):
            groups[GROUPS[name]] = groups.get(GROUPS[name], 0) + float(contribution)
        result.update(
            score=round(percentile(margin, reference), 1),
            state="experimental",
            margin=margin,
            baseline_margin=float(contributions[-1]),
            contributions=sorted(
                [
                    {"feature": name, "value": row.get(name), "contribution": float(c)}
                    for name, c in zip(FEATURES, contributions[:-1])
                ],
                key=lambda v: abs(v["contribution"]),
                reverse=True,
            )[:8],
            groups=[{"name": k, "contribution": v} for k, v in groups.items()],
        )
        return result

    def score_game(self, game):
        result = {
            "score": None,
            "state": "insufficient_data",
            "model_version": self.card["version"],
            "reference_count": 0,
            "contributions": [],
        }
        if not game_eligibility(game):
            return result
        if not self.game:
            return dict(result, state="model_not_trained")
        reference = self.game_card["reference"]
        result["reference_count"] = len(reference)
        if len(reference) < self.game_card["minimum_reference"]:
            return dict(result, state="insufficient_reference")
        row = game_residual_features(game, self.norm, self.card["norm_scale"])
        contributions = self.game.predict(game_matrix([row]), pred_contrib=True, num_threads=MODEL_JOBS)[0]
        margin = float(sum(contributions))
        result.update(
            score=round(
                percentile(margin, reference, self.game_card.get("percentile_estimator", "midrank")), 1
            ),
            score_interval_95=percentile_interval(margin, reference),
            state="experimental",
            margin=margin,
            reference_distribution=reference_spread(margin, reference),
            contributions=sorted(
                [
                    {
                        "feature": name,
                        "label": GAME_PHRASES.get(name, name.replace("_", " ")),
                        "value": row.get(name),
                        "contribution": float(c),
                    }
                    for name, c in zip(GAME_FEATURES, contributions[:-1])
                ],
                key=lambda v: abs(v["contribution"]),
                reverse=True,
            )[:6],
        )
        return result


def active_scorer(pool, platform="chess.com", artifacts=ARTIFACTS):
    active = read_json(artifacts / f"active-{platform}-{pool}.json")
    if not active:
        return None
    directory = (artifacts / active["version"]).resolve()
    if directory.parent != artifacts.resolve():
        raise ValueError("Invalid active artifact path")
    return Scorer(directory)


def calibrated_scores(ratings, margins, references):
    scores = []
    for rating, margin in zip(ratings, margins):
        peers = references.get(str(band(rating)), [])
        scores.append(round(percentile(margin, peers), 1) if len(peers) >= MIN_REFERENCE else np.nan)
    return np.asarray(scores, dtype=float)

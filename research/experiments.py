from __future__ import annotations

import hashlib
import json
import pickle
import sys
import warnings
from pathlib import Path

import lightgbm as lgb
import numpy as np
from sklearn.ensemble import ExtraTreesClassifier, HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score, roc_curve
from sklearn.model_selection import StratifiedKFold
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import QuantileTransformer, StandardScaler
from sklearn.svm import SVC

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")

from fairplay.engine_features import CONTEXT_ENGINE_FEATURES, aggregate
from fairplay.features import ENGINE_FEATURES
from fairplay.ml import MIN_REFERENCE, band, calibrated_scores
from fairplay.signals import FORM, TEMPO
from research.build_dataset import OUT
from research.deepsets import DeepSets

CURRENT = [
    "account_age_log",
    "rating_gain",
    "rating_slope",
    "rating_volatility",
    "result_residual",
    "win_rate",
    "games_per_day",
    "active_day_fraction",
    "opponent_repeat_share",
    "positive_interval_share",
    "rating_reversal_rate",
    "plateau_interval_share",
    "balanced_volume",
]
TIMING = [
    "median_seconds",
    "time_iqr_ratio",
    "log_time_mad",
    "time_entropy",
    "band_5_8_share",
    "near_zero_share",
    "scramble_share",
    "forced_median",
    "recapture_median",
    "time_branch_correlation",
    "time_autocorrelation",
    "game_median_spread",
]
ENGINE = ENGINE_FEATURES + CONTEXT_ENGINE_FEATURES
NULL = ["move_time_residual", "move_time_residual_spread", "match_z", "loss_residual", "clean_excess"]
GAP = ["slow_minus_fast", "slow_minus_fast_weighted"]
MIN_POOL_GAMES = 20


def load(name):
    with open(OUT / f"{name}.table.pkl", "rb") as handle:
        rows = pickle.load(handle)
    platform = "chesscom" if name.startswith("chess") else "lichess"
    cross_path = OUT / f"cross-{platform}.json"
    cross = json.loads(cross_path.read_text()) if cross_path.exists() else {}
    pool = name.rsplit("-", 1)[1]
    for row in rows:
        entry = cross.get(row["username"].lower())
        if entry:
            slow, fast = entry.get("rapid") or {}, entry.get("blitz") or {}
            if slow.get("rating") and fast.get("rating"):
                support = min(slow.get("games") or 0, fast.get("games") or 0)
                gap = slow["rating"] - fast["rating"]
                row["features"]["slow_minus_fast"] = gap if support >= MIN_POOL_GAMES else None
                row["features"]["slow_minus_fast_weighted"] = gap * support / (support + 30)
        if row["positions"]:
            row["features"].update(aggregate(row["positions"]))
    return rows, pool


def norm_member(row):
    return (
        row["label"] == 0
        and not row["title"]
        and row["role"] in {"train", "validation"}
        and hashlib.sha256(f"null:{row['account_id']}".encode()).digest()[0] < 52
    )


def add_null_residuals(rows):
    null_rows = [r for r in rows if norm_member(r)]
    positions = [p for r in null_rows for p in r["positions"]]
    if len(positions) < 2000:
        return

    def inputs(items):
        return np.array(
            [
                [
                    p["rating"],
                    p["ply"],
                    p["branching"],
                    p["best_gap"],
                    np.nan if p["clock_fraction"] is None else p["clock_fraction"],
                    p["material"],
                ]
                for p in items
            ],
            dtype=float,
        )

    x = inputs(positions)
    options = dict(
        n_estimators=200,
        num_leaves=15,
        min_child_samples=100,
        learning_rate=0.03,
        verbosity=-1,
        n_jobs=8,
        random_state=7,
    )
    match = lgb.LGBMClassifier(**options).fit(x, [p["top1"] for p in positions])
    loss = lgb.LGBMRegressor(**options).fit(x, np.log1p([p["cp_loss"] for p in positions]))
    clean = lgb.LGBMClassifier(**options).fit(x, [p["cp_loss"] <= 10 for p in positions])
    pace = lgb.LGBMRegressor(**options).fit(x, np.log1p([p["seconds"] for p in positions]))
    loss_scale = float(np.std(np.log1p([p["cp_loss"] for p in positions]) - loss.predict(x)))
    for row in rows:
        if not row["positions"]:
            continue
        items = row["positions"]
        xi = inputs(items)
        expected = match.predict_proba(xi)[:, 1]
        observed = np.array([p["top1"] for p in items])
        residual = (np.log1p([p["cp_loss"] for p in items]) - loss.predict(xi)) / loss_scale
        timing = np.log1p([p["seconds"] for p in items]) - pace.predict(xi)
        row["features"].update(
            match_z=float((observed - expected).sum() / np.sqrt((expected * (1 - expected)).sum() + 1e-9)),
            loss_residual=float(residual.mean()),
            clean_excess=float(
                np.mean(np.array([p["cp_loss"] <= 10 for p in items]) - clean.predict_proba(xi)[:, 1])
            ),
            move_time_residual=float(timing.mean()),
            move_time_residual_spread=float(timing.std()),
        )


def table(rows, names):
    return np.array(
        [[np.nan if r["features"].get(n) is None else r["features"][n] for n in names] for r in rows],
        dtype=float,
    )


def linear(c=0.05):
    def build(x, y):
        model = make_pipeline(
            SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
            QuantileTransformer(n_quantiles=200, output_distribution="normal"),
            LogisticRegression(C=c, class_weight="balanced", max_iter=2000),
        )
        return model.fit(x, y).decision_function

    return build


def current_logistic(x, y):
    model = make_pipeline(
        SimpleImputer(strategy="constant", fill_value=0, keep_empty_features=True),
        StandardScaler(),
        LogisticRegression(C=0.2, class_weight="balanced", max_iter=500, random_state=42),
    )
    return model.fit(x, y).decision_function


def boosted(**options):
    def build(x, y):
        settings = (
            dict(
                n_estimators=300,
                learning_rate=0.02,
                num_leaves=7,
                max_depth=3,
                min_child_samples=40,
                reg_lambda=10,
                subsample=0.8,
                subsample_freq=1,
                colsample_bytree=0.7,
                class_weight="balanced",
                verbosity=-1,
                n_jobs=8,
                random_state=42,
            )
            | options
        )
        model = lgb.LGBMClassifier(**settings).fit(x, y)
        return lambda z: model.predict_proba(z, raw_score=True)

    return build


def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def forest(kind, **options):
    def build(x, y):
        model = make_pipeline(
            SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True), kind(**options)
        ).fit(x, y)
        return lambda z: logit(model.predict_proba(z)[:, 1])

    return build


def mlp(x, y):
    positives = np.where(y == 1)[0]
    ix = np.r_[
        np.arange(len(y)), np.tile(positives, max(0, int((y == 0).sum() / max(1, len(positives))) // 2))
    ]
    models = [
        make_pipeline(
            SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
            QuantileTransformer(n_quantiles=200, output_distribution="normal"),
            MLPClassifier((32, 16), alpha=2.0, max_iter=300, random_state=s),
        ).fit(x[ix], y[ix])
        for s in range(3)
    ]
    return lambda z: logit(np.mean([m.predict_proba(z)[:, 1] for m in models], axis=0))


def svm(x, y):
    model = make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
        QuantileTransformer(n_quantiles=200, output_distribution="normal"),
        SVC(C=0.3, gamma=0.01, class_weight="balanced"),
    )
    return model.fit(x, y).decision_function


def blend(*builders):
    def build(x, y):
        parts = [b(x, y) for b in builders]
        scales = [(np.mean(p(x)), np.std(p(x)) + 1e-9) for p in parts]
        return lambda z: np.mean([(p(z) - m) / s for p, (m, s) in zip(parts, scales)], axis=0)

    return build


EXTRA_TREES = forest(
    ExtraTreesClassifier,
    n_estimators=500,
    min_samples_leaf=15,
    max_features=0.5,
    class_weight="balanced",
    n_jobs=8,
    random_state=42,
)
FOREST = forest(
    RandomForestClassifier,
    n_estimators=500,
    min_samples_leaf=15,
    max_features="sqrt",
    class_weight="balanced_subsample",
    n_jobs=8,
    random_state=42,
)
HIST = forest(
    HistGradientBoostingClassifier,
    learning_rate=0.02,
    max_iter=300,
    max_leaf_nodes=7,
    min_samples_leaf=40,
    l2_regularization=10,
    class_weight="balanced",
    random_state=42,
)


def candidates(rows):
    everything = CURRENT + TIMING + FORM + TEMPO
    has_engine = np.mean([bool(r["positions"]) for r in rows]) > 0.5
    sets = {
        "current": CURRENT,
        "current+gap": CURRENT + GAP,
        "current+timing": CURRENT + TIMING,
        "current+form": CURRENT + FORM,
        "current+tempo": CURRENT + TEMPO,
        "all_play": everything,
        "all_play+gap": everything + GAP,
    }
    if has_engine:
        sets |= {
            "current+engine": CURRENT + ENGINE,
            "current+engine+null": CURRENT + ENGINE + NULL,
            "everything": everything + GAP + ENGINE + NULL,
        }
    out = {"baseline_live_recipe": (CURRENT, current_logistic)}
    for label, names in sets.items():
        out[f"logistic[{label}]"] = (names, linear())
        out[f"lightgbm[{label}]"] = (names, boosted())
    widest = sets.get("everything", sets["all_play+gap"])
    for label, names in [("widest", widest), ("current+form", CURRENT + FORM + GAP)]:
        out[f"extra_trees[{label}]"] = (names, EXTRA_TREES)
        out[f"random_forest[{label}]"] = (names, FOREST)
        out[f"hist_boost[{label}]"] = (names, HIST)
        out[f"mlp[{label}]"] = (names, mlp)
        out[f"svm_rbf[{label}]"] = (names, svm)
        out[f"blend[{label}]"] = (names, blend(linear(), boosted(), EXTRA_TREES))
    out["deep_sets[games+current]"] = (CURRENT, DeepSets(window=0))
    out["sequence_net[games+current]"] = (CURRENT, DeepSets(window=1))
    out["deep_sets[games+widest]"] = (widest, DeepSets(window=0))
    return out


def fit_predict(spec, train, groups):
    names, builder = spec
    y = np.array([r["label"] for r in train])
    if isinstance(builder, DeepSets):
        model = DeepSets(builder.window).fit([r["sequence"] for r in train], table(train, names), y)
        return [
            model.margin([r["sequence"] for r in group], table(group, names)) if group else np.array([])
            for group in groups
        ]
    predict = builder(table(train, names), y)
    return [predict(table(group, names)) if group else np.array([]) for group in groups]


def peers(reference, margins):
    out = {}
    for row, margin in zip(reference, margins):
        out.setdefault(str(band(row["features"]["rating"])), []).append(float(margin))
    return out


def measure(evaluate, scores, titled, titled_scores):
    y = np.array([r["label"] for r in evaluate])
    ok = np.isfinite(scores)
    y, scores = y[ok], scores[ok]
    fpr, tpr, _ = roc_curve(y, scores)
    stress = titled_scores[np.isfinite(titled_scores)]
    return {
        "auc": float(roc_auc_score(y, scores)),
        "ap": float(average_precision_score(y, scores)),
        "recall_at_2pct_fpr": float(np.interp(0.02, fpr, tpr)),
        "recall_at_10pct_fpr": float(np.interp(0.10, fpr, tpr)),
        "recall98": float(np.mean(scores[y == 1] >= 98)),
        "flag98": float(np.mean(scores[y == 0] >= 98)),
        "recall75": float(np.mean(scores[y == 1] >= 75)),
        "flag75": float(np.mean(scores[y == 0] >= 75)),
        "titled98": float(np.mean(stress >= 98)) if len(stress) else None,
        "scored": int(ok.sum()),
        "positives": int(y.sum()),
    }


def split(rows):
    plain = [r for r in rows if not r["title"] and not norm_member(r)]
    development = [r for r in plain if r["role"] in {"train", "validation"}]
    reference = [r for r in plain if r["role"] == "reference" and r["label"] == 0]
    test = [r for r in plain if r["role"] == "test"]
    titled = sorted(
        [r for r in rows if r["title"]],
        key=lambda r: hashlib.sha256(f"titled-split:{r['account_id']}".encode()).digest(),
    )
    cut = int(len(titled) * 0.4)
    return development, reference, test, titled[:cut], titled[cut:]


def cross_validate(name, only=None, repeats=2):
    rows, _ = load(name)
    add_null_residuals(rows)
    development, reference, _, titled, _ = split(rows)
    y = np.array([r["label"] for r in development])
    print(
        name,
        "development",
        len(development),
        "positive",
        int(y.sum()),
        "reference",
        len(reference),
        "titled",
        len(titled),
        flush=True,
    )
    path = OUT / f"cv-{name}.json"
    results = json.loads(path.read_text()) if path.exists() else {}
    for label, spec in candidates(rows).items():
        if only and not any(key in label for key in only):
            continue
        folds = []
        for repeat in range(repeats):
            for train_index, held_index in StratifiedKFold(5, shuffle=True, random_state=repeat).split(
                development, y
            ):
                train = [development[i] for i in train_index]
                held = [development[i] for i in held_index]
                held_m, ref_m, titled_m = fit_predict(spec, train, [held, reference, titled])
                table_ = peers(reference, ref_m)
                folds.append(
                    measure(
                        held,
                        calibrated_scores(held, held_m, table_, minimum=MIN_REFERENCE),
                        titled,
                        calibrated_scores(titled, titled_m, table_, minimum=MIN_REFERENCE),
                    )
                )
        results[label] = {
            key: float(np.mean([f[key] for f in folds if f[key] is not None]))
            if any(f[key] is not None for f in folds)
            else None
            for key in folds[0]
        }
        results[label]["ap_std"] = float(np.std([f["ap"] for f in folds]))
        path.write_text(json.dumps(results, indent=1))
        r = results[label]
        print(
            f"{label:42s} ap {r['ap']:.3f} auc {r['auc']:.3f} r@2% {r['recall_at_2pct_fpr']:.3f} r@10% {r['recall_at_10pct_fpr']:.3f} | 98: {r['recall98']:.3f}/{r['flag98']:.3f} titled {r['titled98']} | 75: {r['recall75']:.3f}/{r['flag75']:.3f}",
            flush=True,
        )


def final_test(name, labels):
    rows, _ = load(name)
    add_null_residuals(rows)
    development, reference, test, _, titled = split(rows)
    specs = candidates(rows)
    y = np.array([r["label"] for r in test])
    scored = {}
    for label in labels:
        test_m, ref_m, titled_m = fit_predict(specs[label], development, [test, reference, titled])
        table_ = peers(reference, ref_m)
        scored[label] = calibrated_scores(test, test_m, table_, minimum=MIN_REFERENCE)
        result = measure(
            test, scored[label], titled, calibrated_scores(titled, titled_m, table_, minimum=MIN_REFERENCE)
        )
        print(
            name,
            label,
            json.dumps({k: round(v, 3) if isinstance(v, float) else v for k, v in result.items()}),
            flush=True,
        )
    base = scored[labels[0]]
    rng = np.random.default_rng(0)
    for label in labels[1:]:
        ok = np.isfinite(base) & np.isfinite(scored[label])
        a, b, t = base[ok], scored[label][ok], y[ok]
        deltas = []
        for _ in range(1000):
            ix = rng.integers(0, len(t), len(t))
            if 0 < t[ix].sum() < len(t):
                deltas.append(
                    [
                        average_precision_score(t[ix], b[ix]) - average_precision_score(t[ix], a[ix]),
                        roc_auc_score(t[ix], b[ix]) - roc_auc_score(t[ix], a[ix]),
                    ]
                )
        low, high = np.quantile(deltas, [0.025, 0.975], axis=0)
        print(
            name,
            label,
            f"minus {labels[0]}: AP [{low[0]:+.3f}, {high[0]:+.3f}] AUC [{low[1]:+.3f}, {high[1]:+.3f}]",
            flush=True,
        )


if __name__ == "__main__":
    mode, name, extra = sys.argv[1], sys.argv[2], sys.argv[3:]
    if mode == "cv":
        cross_validate(name, extra or None)
    else:
        final_test(name, extra)

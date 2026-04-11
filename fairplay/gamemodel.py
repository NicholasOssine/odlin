from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from .engine_features import analyze_position, open_engine
from .features import (
    FEATURE_VERSION,
    GAME_FEATURES,
    GAME_PHRASES,
    GAME_RESIDUALS,
    game_eligibility,
    game_features,
)
from .ml import (
    MODEL_JOBS,
    PERCENTILE_ESTIMATOR,
    band,
    context_matrix,
    game_residual_features,
    label,
    percentile,
    percentile_interval,
    reference_spread,
    reference_threshold,
    summary_metrics,
)
from .storage import ARTIFACTS, read_json, write_json

GAME_ENGINE_FEATURES = [
    "game_top1_share",
    "game_top3_share",
    "game_mean_cp_loss",
    "game_median_cp_loss",
    "game_max_cp_loss",
    "game_clean_share",
    "game_only_move_match",
    "game_top1_streak",
    "game_quality_time_correlation",
    "game_quality_branch_correlation",
]
BANDED = [
    "game_top1_share",
    "game_top3_share",
    "game_mean_cp_loss",
    "game_median_cp_loss",
    "game_clean_share",
    "game_only_move_match",
]
GAME_BAND_FEATURES = [f"{name}_for_rating" for name in BANDED]
GAME_CONTEXT_FEATURES = ["game_rating", "game_rating_gap"]
QUALITY_CONTEXT = ["ply", "seconds", "branching", "clock_fraction", "material", "rating", "best_gap"]
GAME_QUALITY_FEATURES = [
    "game_quality_mean",
    "game_quality_std",
    "game_quality_q90",
    "game_better_than_expected_share",
    "game_quality_streak",
]
GAME_TEMPO_FEATURES = [
    "game_base_seconds",
    "game_increment",
    "game_median_over_budget",
    "game_spread_over_budget",
    "game_long_think_share",
    "game_snap_move_share",
]
GAME_MODEL_FEATURES = (
    GAME_FEATURES
    + GAME_ENGINE_FEATURES
    + GAME_CONTEXT_FEATURES
    + GAME_BAND_FEATURES
    + GAME_QUALITY_FEATURES
    + GAME_TEMPO_FEATURES
)
GAME_MODEL_PHRASES = dict(GAME_PHRASES) | {
    "game_top1_share": "Engine's first choice, often",
    "game_top3_share": "Inside the engine's top three",
    "game_mean_cp_loss": "Little evaluation given away",
    "game_median_cp_loss": "Typical move near best",
    "game_max_cp_loss": "No real mistakes",
    "game_clean_share": "Almost every move near best",
    "game_only_move_match": "Found the only good move",
    "game_top1_streak": "Long run of best moves",
    "game_quality_time_correlation": "Quality unrelated to time spent",
    "game_quality_branch_correlation": "Quality unrelated to difficulty",
    "game_rating": "Rating level",
    "game_rating_gap": "Rating difference",
    "game_top1_share_for_rating": "More first choices than this rating plays",
    "game_top3_share_for_rating": "More top-three moves than this rating plays",
    "game_mean_cp_loss_for_rating": "Loses less than this rating usually does",
    "game_median_cp_loss_for_rating": "Typical move better than this rating plays",
    "game_clean_share_for_rating": "More near-best moves than this rating plays",
    "game_only_move_match_for_rating": "Finds only-moves more than this rating does",
    "game_quality_mean": "Played above this rating for the difficulty",
    "game_quality_std": "Uneven quality across the game",
    "game_quality_q90": "Best moments far above this rating",
    "game_better_than_expected_share": "Many moves better than expected",
    "game_quality_streak": "Long run of better-than-expected moves",
    "game_base_seconds": "Starting clock",
    "game_increment": "Increment",
    "game_median_over_budget": "Pace against the clock available",
    "game_spread_over_budget": "Timing spread against the clock available",
    "game_long_think_share": "Long thinks for this time control",
    "game_snap_move_share": "Snap moves for this time control",
}
VARIANTS = {
    "full": lambda: GAME_MODEL_FEATURES,
    "rating-blind": lambda: [name for name in GAME_MODEL_FEATURES if name not in GAME_CONTEXT_FEATURES],
    "no-quality-norm": lambda: [
        name for name in GAME_MODEL_FEATURES if name not in GAME_CONTEXT_FEATURES + GAME_QUALITY_FEATURES
    ],
    "no-tempo": lambda: [
        name for name in GAME_MODEL_FEATURES if name not in GAME_CONTEXT_FEATURES + GAME_TEMPO_FEATURES
    ],
    "band-relative": lambda: GAME_FEATURES + GAME_BAND_FEATURES,
    "timing-only": lambda: list(GAME_FEATURES),
}
MIN_ENGINE_POSITIONS = 3
MIN_BAND_REFERENCE = 300
MAX_BAND_REFERENCE = 3000
MIN_VALIDATED_BANDS = 2
REFINEMENT_ROUNDS = 2
REFINEMENT_KEEP = 0.5
MIN_TRAINING_GAMES = 2000
MIN_POSITIVE_GAMES = 200
ROLES = ["train", "validation", "reference", "test", "titled", "titled_selection"]


def correlation(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if len(a) < 4 or np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def engine_game_features(positions):
    features = {name: None for name in GAME_ENGINE_FEATURES}
    if len(positions) < MIN_ENGINE_POSITIONS:
        return features
    ordered = sorted(positions, key=lambda row: row.get("ply", 0))
    loss = np.array([row["cp_loss"] for row in ordered], dtype=float)
    top1 = np.array([row["top1"] for row in ordered], dtype=float)
    quality = -np.log1p(loss)
    streak = best = 0
    for value in top1:
        streak = streak + 1 if value else 0
        best = max(best, streak)
    only_move = [row["top1"] for row in ordered if row.get("best_gap", 0) >= 80]
    features.update(
        game_top1_share=float(top1.mean()),
        game_top3_share=float(np.mean([row["top3"] for row in ordered])),
        game_mean_cp_loss=float(loss.mean()),
        game_median_cp_loss=float(np.median(loss)),
        game_max_cp_loss=float(loss.max()),
        game_clean_share=float(np.mean(loss <= 10)),
        game_only_move_match=float(np.mean(only_move)) if only_move else None,
        game_top1_streak=float(best),
        game_quality_time_correlation=correlation(quality, np.log1p([row["seconds"] for row in ordered])),
        game_quality_branch_correlation=correlation(quality, np.log1p([row["branching"] for row in ordered])),
    )
    return features


def tempo_features(game):
    features = {name: None for name in GAME_TEMPO_FEATURES}
    moves = [m for m in game["moves"] if m.get("eligible")]
    base = next((m.get("base") for m in game["moves"] if m.get("base")), None)
    if not moves or not base:
        return features
    times = np.array([m["seconds"] for m in moves], dtype=float)
    increment = next((m.get("increment") for m in game["moves"] if m.get("increment") is not None), 0) or 0
    budget = max(1e-6, base / 40 + increment)
    features.update(
        game_base_seconds=float(base),
        game_increment=float(increment),
        game_median_over_budget=float(np.median(times) / budget),
        game_spread_over_budget=float((np.percentile(times, 75) - np.percentile(times, 25)) / budget),
        game_long_think_share=float(np.mean(times > 3 * budget)),
        game_snap_move_share=float(np.mean(times < 0.25 * budget)),
    )
    return features


def positions_index(engine_dir):
    index = {}
    for path in sorted(Path(engine_dir).glob("*.json")):
        blob = read_json(path)
        if not blob:
            continue
        by_game = {}
        for row in blob.get("positions", []):
            by_game.setdefault(row.get("game_id"), []).append(row)
        index[blob.get("account_id")] = by_game
    return index


def quality_matrix(positions):
    return np.array(
        [
            [row.get(key) if row.get(key) is not None else np.nan for key in QUALITY_CONTEXT]
            for row in positions
        ],
        dtype=float,
    )


def fit_quality_norm(positions, seed=42):
    if len(positions) < 2000:
        return None, None
    target = np.log1p([row["cp_loss"] for row in positions])
    model = lgb.LGBMRegressor(
        n_estimators=120,
        num_leaves=15,
        min_child_samples=60,
        learning_rate=0.08,
        n_jobs=MODEL_JOBS,
        verbosity=-1,
        random_state=seed,
    )
    model.fit(quality_matrix(positions), target)
    booster = model.booster_
    residual = target - booster.predict(quality_matrix(positions), num_threads=MODEL_JOBS)
    return booster, float(max(np.std(residual), 1e-6))


def quality_features(positions, norm, scale):
    features = {name: None for name in GAME_QUALITY_FEATURES}
    if norm is None or len(positions) < MIN_ENGINE_POSITIONS:
        return features
    ordered = sorted(positions, key=lambda row: row.get("ply", 0))
    expected = norm.predict(quality_matrix(ordered), num_threads=1)
    residual = (expected - np.log1p([row["cp_loss"] for row in ordered])) / scale
    streak = best = 0
    for value in residual:
        streak = streak + 1 if value > 0.5 else 0
        best = max(best, streak)
    features.update(
        game_quality_mean=float(np.mean(residual)),
        game_quality_std=float(np.std(residual)),
        game_quality_q90=float(np.quantile(residual, 0.9)),
        game_better_than_expected_share=float(np.mean(residual > 1)),
        game_quality_streak=float(best),
    )
    return features


def account_residuals(games, norm, scale):
    payload, spans = [], []
    for game in games:
        moves = [m for m in game["moves"] if m["eligible"]]
        spans.append((len(payload), len(moves)))
        payload.extend(moves)
    if not payload:
        return [{name: None for name in GAME_RESIDUALS} for _ in games]
    values = (
        np.log1p([m["seconds"] for m in payload]) - norm.predict(context_matrix(payload), num_threads=1)
    ) / scale
    summaries = []
    for start, count in spans:
        window = values[start : start + count]
        summaries.append(
            {
                name: float(value)
                for name, value in zip(
                    GAME_RESIDUALS,
                    [
                        np.mean(window),
                        np.mean(abs(window)),
                        np.std(window),
                        np.quantile(window, 0.9),
                        np.mean(abs(window) > 2),
                    ],
                )
            }
            if count
            else {name: None for name in GAME_RESIDUALS}
        )
    return summaries


def game_row(game, positions, norm, scale):
    row = game_residual_features(game, norm, scale) | engine_game_features(positions)
    row["game_rating"] = game.get("rating")
    row["game_rating_gap"] = (
        (game.get("rating") or 0) - (game.get("opponent_rating") or 0)
        if game.get("rating") and game.get("opponent_rating")
        else None
    )
    return row


def band_norms(rows, meta, mask):
    norms = {}
    for name in BANDED:
        grouped = {}
        for row, info, keep in zip(rows, meta, mask):
            if keep and info["rating"] and row.get(name) is not None:
                grouped.setdefault(str(band(info["rating"])), []).append(row[name])
        for edge, values in grouped.items():
            if len(values) >= 30:
                norms.setdefault(edge, {})[name] = [float(np.mean(values)), float(max(np.std(values), 1e-6))]
    return norms


def apply_band_norms(row, rating, norms):
    table = norms.get(str(band(rating))) if rating else None
    for name in BANDED:
        value, reference = row.get(name), (table or {}).get(name)
        sign = -1 if "cp_loss" in name else 1
        row[f"{name}_for_rating"] = (
            sign * (value - reference[0]) / reference[1] if value is not None and reference else None
        )
    return row


def matrix(rows, names=None):
    names = names or GAME_MODEL_FEATURES
    return np.array(
        [[row.get(k) if row.get(k) is not None else np.nan for k in names] for row in rows], dtype=float
    )


def cached_rows(
    dataset,
    engine_dir,
    norm,
    scale,
    pool,
    platform,
    cache=None,
    on_progress=None,
    limit=None,
    require_engine=True,
):
    if cache and Path(cache).exists():
        blob = json.loads(Path(cache).read_text(encoding="utf-8"))
        return blob["rows"], blob["meta"], blob["accounts"], blob["shared"]
    rows, meta, accounts, shared = collect_rows(
        dataset, engine_dir, norm, scale, pool, platform, on_progress, limit, require_engine
    )
    if cache:
        Path(cache).write_text(
            json.dumps({"rows": rows, "meta": meta, "accounts": accounts, "shared": shared}), encoding="utf-8"
        )
    return rows, meta, accounts, shared


def titled_halves(meta, seed="fairplay-game-v1"):
    selection = set()
    for info in meta:
        if (
            info["titled"]
            and int(hashlib.sha256(f"{seed}:{info['account_id']}".encode()).hexdigest(), 16) % 2
        ):
            selection.add(info["account_id"])
    return selection


def positions_by_game(engine_file):
    grouped = {}
    for row in (read_json(engine_file) or {}).get("positions", []):
        grouped.setdefault(row.get("game_id"), []).append(row)
    return grouped


def collect_rows(
    dataset: Path,
    engine_dir: Path,
    norm,
    scale,
    pool,
    platform,
    on_progress=None,
    limit=None,
    require_engine=True,
):
    files = [p for p in sorted(dataset.glob("*.json")) if not p.name.endswith(".error.json")][:limit]
    rows, meta, seen_games = [], [], {}
    accounts = 0
    for index, path in enumerate(files):
        snap = read_json(path)
        if not snap or snap.get("pool") != pool or snap.get("platform", "chess.com") != platform:
            continue
        if snap.get("feature_version") != FEATURE_VERSION or snap.get("synthetic"):
            continue
        outcome, role = label(snap), snap.get("cohort_role")
        if outcome is None or role not in ROLES:
            continue
        grouped = positions_by_game(engine_dir / path.name)
        rating = snap.get("features", {}).get("rating")
        accounts += 1
        usable = [
            game
            for game in snap.get("games", [])
            if game_eligibility(game)
            and (not require_engine or len(grouped.get(game.get("id"), [])) >= MIN_ENGINE_POSITIONS)
        ]
        residuals = dict(zip((game.get("id") for game in usable), account_residuals(usable, norm, scale)))

        def pending_row(game, positions):
            return (
                game_features(game)
                | residuals[game["id"]]
                | engine_game_features(positions)
                | tempo_features(game)
                | {
                    "game_rating": game.get("rating"),
                    "game_rating_gap": (game.get("rating") or 0) - (game.get("opponent_rating") or 0)
                    if game.get("rating") and game.get("opponent_rating")
                    else None,
                }
            )

        for game in snap.get("games", []):
            identity = game.get("id")
            if identity in seen_games:
                seen_games[identity] = None
                continue
            seen_games[identity] = len(rows)
            if not game_eligibility(game):
                continue
            positions = grouped.get(identity, [])
            if require_engine and len(positions) < MIN_ENGINE_POSITIONS:
                continue
            rows.append(pending_row(game, positions))
            meta.append(
                {
                    "account_id": snap["account_id"],
                    "role": role,
                    "label": outcome,
                    "titled": bool(snap.get("title")),
                    "rating": game.get("rating") or rating,
                    "positions": len(positions),
                    "game_id": identity,
                }
            )
        if on_progress and index % 250 == 0:
            on_progress(index, len(files), len(rows))
    shared = {identity for identity, value in seen_games.items() if value is None}
    keep = [i for i, row in enumerate(meta) if row["game_id"] not in shared]
    return [rows[i] for i in keep], [meta[i] for i in keep], accounts, len(shared)


def clustered_interval(labels, margins, accounts, draws=200, seed=42):
    rng = np.random.default_rng(seed)
    accounts = np.asarray(accounts)
    unique = np.array(sorted(set(accounts.tolist())))
    index = {}
    for position, name in enumerate(accounts):
        index.setdefault(name, []).append(position)
    index = {name: np.asarray(values) for name, values in index.items()}
    samples = []
    for _ in range(draws):
        picked = np.concatenate([index[name] for name in rng.choice(unique, len(unique))])
        drawn = labels[picked]
        if drawn.min() != drawn.max():
            samples.append(roc_auc_score(drawn, margins[picked]))
    return np.quantile(samples, [0.025, 0.975]).tolist() if samples else None


def operating_points(labels, margins, reference_margins):
    points = {}
    for rate in [0.01, 0.02, 0.05]:
        threshold = reference_threshold(reference_margins, 1 - rate)
        flagged = margins > threshold
        positives, controls = flagged[labels == 1], flagged[labels == 0]
        points[str(rate)] = {
            "threshold": threshold,
            "flagged_share_of_positive_games": float(np.mean(positives)) if len(positives) else None,
            "flagged_share_of_control_games": float(np.mean(controls)) if len(controls) else None,
        }
    return points


def account_metrics(labels, margins, owners, top=3):
    accounts, bags = {}, {}
    for owner, value, outcome in zip(owners, margins, labels):
        bags.setdefault(owner, []).append(value)
        accounts[owner] = outcome
    names = sorted(bags)
    outcomes = np.array([accounts[name] for name in names])
    if len(set(outcomes.tolist())) < 2:
        return None
    worst = np.array([max(bags[name]) for name in names])
    best_few = np.array([float(np.mean(sorted(bags[name], reverse=True)[:top])) for name in names])
    typical = np.array([float(np.mean(bags[name])) for name in names])
    return {
        "accounts": len(names),
        "flagged_accounts": int(outcomes.sum()),
        "roc_auc_worst_game": float(roc_auc_score(outcomes, worst)),
        "roc_auc_top3_mean": float(roc_auc_score(outcomes, best_few)),
        "roc_auc_average_game": float(roc_auc_score(outcomes, typical)),
        "pr_auc_worst_game": float(average_precision_score(outcomes, worst)),
        "note": "Account-level separation built from game ranks alone; the account model scores accounts directly and is not this.",
    }


def refine_positives(values, labels, owners, fitting, booster, keep=0.5):
    margins = booster.predict(values, raw_score=True, num_threads=MODEL_JOBS)
    drop = np.zeros(len(labels), dtype=bool)
    for owner in {owner for owner, positive, inside in zip(owners, labels, fitting) if positive and inside}:
        rows = [
            index
            for index, (name, positive, inside) in enumerate(zip(owners, labels, fitting))
            if name == owner and positive and inside
        ]
        if len(rows) < 3:
            continue
        ranked = sorted(rows, key=lambda index: margins[index], reverse=True)
        for index in ranked[max(1, int(len(rows) * keep)) :]:
            drop[index] = True
    return fitting & ~drop


def promotion_gate(metrics, titled, bands, prevalence):
    clustered = metrics.get("roc_auc_account_clustered_95") or [0, 0]
    pr_interval = metrics.get("pr_auc_bootstrap_95") or [0, 0]
    control_rate = (metrics.get("operating_points", {}).get("0.01", {}) or {}).get(
        "flagged_share_of_control_games"
    )
    checks = {
        "at_least_2000_test_games": metrics.get(
            "test_games", metrics.get("unmarked_controls", 0) + metrics.get("positive_proxies", 0)
        )
        >= 2000,
        "at_least_200_flagged_test_games": metrics.get(
            "test_flagged_games", metrics.get("positive_proxies", 0)
        )
        >= 200,
        "at_least_100_test_accounts": metrics.get("accounts", 0) >= 100,
        "account_clustered_roc_auc_lower_95_at_least_0_55": clustered[0] >= 0.55,
        "pr_auc_lower_95_above_prevalence": pr_interval[0] > prevalence,
        "control_games_flagged_at_1pct_threshold_at_most_2pct": control_rate is not None
        and control_rate <= 0.02,
        "titled_games_flagged_at_99th_at_most_5pct": (titled.get("flagged_share_at_99th") is None)
        or titled["flagged_share_at_99th"] <= 0.05,
        "at_least_two_reference_rating_bands": bands >= MIN_VALIDATED_BANDS,
    }
    return {
        "eligible": all(checks.values()),
        "checks": checks,
        "test_prevalence": round(prevalence, 4),
        "note": "Engineering gate for local experimental activation. A game rank is screening context, never proof about one game.",
    }


def normalize_rows(rows, meta, engine_dir, fitting, labels):
    norms = band_norms(rows, meta, fitting & (labels == 0))
    for row, info in zip(rows, meta):
        apply_band_norms(row, info["rating"], norms)
    index = positions_index(engine_dir)
    positions = [index.get(info["account_id"], {}).get(info["game_id"], []) for info in meta]
    control_positions = [
        position
        for group, keep, outcome in zip(positions, fitting, labels)
        if keep and outcome == 0
        for position in group
    ]
    quality_norm, quality_scale = fit_quality_norm(control_positions)
    for row, group in zip(rows, positions):
        row.update(quality_features(group, quality_norm, quality_scale))
    return norms, quality_norm, quality_scale, len(control_positions)


def transfer_rows(cache, engine_dir):
    blob = json.loads(Path(cache).read_text(encoding="utf-8"))
    rows, meta = blob["rows"], blob["meta"]
    roles = np.array([info["role"] for info in meta])
    labels = np.array([info["label"] for info in meta])
    titled = np.array([info["titled"] for info in meta])
    fitting = (roles == "train") & ~titled
    normalize_rows(rows, meta, Path(engine_dir), fitting, labels)
    keep = [index for index, use in enumerate(fitting) if use]
    return [rows[index] for index in keep], [dict(meta[index], transferred=True) for index in keep]


def train_games(
    dataset: Path,
    engine_dir: Path,
    source_artifact: Path,
    output: Path,
    pool="rapid",
    platform="chess.com",
    on_progress=None,
    limit=None,
    min_games=MIN_TRAINING_GAMES,
    min_positive=MIN_POSITIVE_GAMES,
    min_band_reference=MIN_BAND_REFERENCE,
    features=None,
    cache=None,
    transfer_cache=None,
    transfer_engine_dir=None,
):
    started = time.perf_counter()
    card = read_json(source_artifact / "model-card.json")
    if not card or card.get("feature_version") != FEATURE_VERSION:
        raise ValueError("The source artifact must be a current account model with a fitted timing norm.")
    norm = lgb.Booster(model_file=str(source_artifact / "norm.txt"))
    scale = card["norm_scale"]
    names = features or GAME_MODEL_FEATURES
    needs_engine = bool(set(names) & set(GAME_ENGINE_FEATURES + GAME_BAND_FEATURES + GAME_QUALITY_FEATURES))
    rows, meta, accounts, shared = cached_rows(
        dataset, engine_dir, norm, scale, pool, platform, cache, on_progress, limit, needs_engine
    )
    if not rows:
        raise ValueError("No eligible games. Snapshots need full move lists and engine sidecars.")
    roles = np.array([m["role"] for m in meta])
    labels = np.array([m["label"] for m in meta])
    owners = np.array([m["account_id"] for m in meta])
    titled = np.array([m["titled"] for m in meta])
    fitting = (roles == "train") & ~titled
    validation = (roles == "validation") & ~titled
    norms, quality_norm, quality_scale, control_count = normalize_rows(
        rows, meta, engine_dir, fitting, labels
    )
    borrowed = 0
    if transfer_cache:
        extra_rows, extra_meta = transfer_rows(transfer_cache, transfer_engine_dir or engine_dir)
        borrowed = len(extra_rows)
        rows, meta = rows + extra_rows, meta + extra_meta
        roles = np.concatenate([roles, np.array(["train"] * borrowed)])
        labels = np.concatenate([labels, np.array([info["label"] for info in extra_meta])])
        owners = np.concatenate([owners, np.array([info["account_id"] for info in extra_meta])])
        titled = np.concatenate([titled, np.zeros(borrowed, dtype=bool)])
        fitting = np.concatenate([fitting, np.ones(borrowed, dtype=bool)])
        validation = np.concatenate([validation, np.zeros(borrowed, dtype=bool)])
    values = matrix(rows, names)
    if fitting.sum() < min_games or labels[fitting].sum() < min_positive:
        raise ValueError(
            f"Need at least {min_games} training games including {min_positive} from flagged accounts; found {int(fitting.sum())} and {int(labels[fitting].sum())}."
        )
    if len(set(labels[validation])) < 2:
        raise ValueError("The validation role needs games from both flagged and unmarked accounts.")

    def fit(mask):
        model = lgb.LGBMClassifier(
            n_estimators=700,
            learning_rate=0.03,
            num_leaves=31,
            max_depth=6,
            min_child_samples=40,
            reg_lambda=5,
            subsample=0.8,
            subsample_freq=1,
            colsample_bytree=0.8,
            class_weight="balanced",
            n_jobs=MODEL_JOBS,
            verbosity=-1,
            random_state=42,
        )
        model.fit(
            values[mask],
            labels[mask],
            eval_set=[(values[validation], labels[validation])],
            eval_metric="average_precision",
            callbacks=[lgb.early_stopping(30, verbose=False)],
        )
        return model.booster_

    booster, rounds = fit(fitting), []
    candidates = [
        (
            summary_metrics(
                labels[validation],
                booster.predict(values[validation], raw_score=True, num_threads=MODEL_JOBS),
            )["pr_auc"],
            0,
            booster,
            fitting,
        )
    ]
    for step in range(1, REFINEMENT_ROUNDS + 1):
        refined = refine_positives(values, labels, owners, fitting, booster, keep=REFINEMENT_KEEP)
        if refined.sum() < min_games or labels[refined].sum() < min_positive:
            break
        fitting, booster = refined, fit(refined)
        score = summary_metrics(
            labels[validation], booster.predict(values[validation], raw_score=True, num_threads=MODEL_JOBS)
        )["pr_auc"]
        candidates.append((score, step, booster, fitting))
    for score, step, _, mask in candidates:
        rounds.append(
            {
                "round": step,
                "training_games": int(mask.sum()),
                "positive_games": int(labels[mask].sum()),
                "validation_pr_auc": score,
            }
        )
    best = max(candidates, key=lambda item: item[0])
    chosen_round, booster, fitting = best[1], best[2], best[3]

    def margins_for(mask):
        return booster.predict(values[mask], raw_score=True, num_threads=MODEL_JOBS)

    reference = (roles == "reference") & ~titled & (labels == 0)
    reference_margins = margins_for(reference)
    banded_reference = {}
    for edge in sorted({band(m["rating"]) for m, keep in zip(meta, reference) if keep and m["rating"]}):
        inside = np.array(
            [bool(keep and m["rating"] and band(m["rating"]) == edge) for m, keep in zip(meta, reference)]
        )
        margins = np.sort(margins_for(inside))
        if len(margins) >= min_band_reference:
            if len(margins) > MAX_BAND_REFERENCE:
                margins = margins[np.linspace(0, len(margins) - 1, MAX_BAND_REFERENCE).astype(int)]
            banded_reference[str(edge)] = [float(value) for value in margins]
    if len(banded_reference) < MIN_VALIDATED_BANDS:
        raise ValueError(
            f"Need {min_band_reference} reference games in at least {MIN_VALIDATED_BANDS} rating bands; found {len(banded_reference)}."
        )
    test = (roles == "test") & ~titled
    test_margins, test_labels = margins_for(test), labels[test]
    metrics = summary_metrics(test_labels, test_margins)
    metrics["roc_auc_account_clustered_95"] = clustered_interval(test_labels, test_margins, owners[test])
    metrics["operating_points"] = operating_points(test_labels, test_margins, reference_margins)
    metrics["test_games"] = int(len(test_labels))
    metrics["test_flagged_games"] = int(test_labels.sum())
    metrics["accounts"] = int(len(set(owners[test])))
    metrics["account_level"] = account_metrics(test_labels, test_margins, owners[test])
    metrics["positive_accounts"] = int(len(set(owners[test][test_labels == 1])))
    per_band = {}
    for edge in sorted({band(m["rating"]) for m, keep in zip(meta, test) if keep and m["rating"]}):
        inside = np.array(
            [keep and m["rating"] is not None and band(m["rating"]) == edge for m, keep in zip(meta, test)]
        )
        if inside.sum():
            per_band[str(edge)] = summary_metrics(
                labels[inside], booster.predict(values[inside], raw_score=True, num_threads=MODEL_JOBS)
            )
    selection_accounts = titled_halves(meta)
    chose = np.array([info["account_id"] in selection_accounts for info in meta])
    titled_selection = titled & chose
    titled_mask = titled & ~chose
    titled_margins = margins_for(titled_mask) if titled_mask.sum() else np.array([])
    threshold_99 = reference_threshold(reference_margins, 0.99)
    importance = sorted(zip(names, booster.feature_importance("gain")), key=lambda pair: -pair[1])
    selection_margins = margins_for(titled_selection) if titled_selection.sum() else np.array([])
    titled_summary = {
        "games": int(titled_mask.sum()),
        "flagged_share_at_99th": float(np.mean(titled_margins > threshold_99))
        if len(titled_margins)
        else None,
        "selection_half_games": int(titled_selection.sum()),
        "selection_half_flagged_share_at_99th": float(np.mean(selection_margins > threshold_99))
        if len(selection_margins)
        else None,
        "note": "Titled accounts are split by account: one half is available for tuning, this stress share is the untouched half.",
    }
    promotion = promotion_gate(
        metrics, titled_summary, len(banded_reference), float(np.mean(test_labels)) if len(test_labels) else 0
    )
    output.mkdir(parents=True, exist_ok=False)
    booster.save_model(str(output / "game-classifier.txt"))
    shutil.copyfile(source_artifact / "norm.txt", output / "norm.txt")
    if quality_norm is not None:
        quality_norm.save_model(str(output / "quality-norm.txt"))
    write_json(
        output / "splits.json",
        {role: sorted({m["account_id"] for m in meta if m["role"] == role}) for role in ROLES},
    )
    game_card = {
        "version": output.name,
        "kind": "game",
        "feature_version": FEATURE_VERSION,
        "pool": pool,
        "platform": platform,
        "source_artifact": source_artifact.name,
        "norm_scale": scale,
        "quality_scale": quality_scale,
        "quality_context": QUALITY_CONTEXT,
        "quality_norm_positions": control_count,
        "transferred_training_games": borrowed,
        "requires_engine": needs_engine,
        "minimum_engine_positions": MIN_ENGINE_POSITIONS,
        "features": names,
        "reference": banded_reference,
        "band_norms": norms,
        "minimum_reference": min_band_reference,
        "percentile_estimator": PERCENTILE_ESTIMATOR,
        "created_at": time.time(),
        "accounts_read": accounts,
        "shared_games_removed": shared,
        "counts": {role: int((roles == role).sum()) for role in ROLES}
        | {
            "training_games": int(fitting.sum()),
            "training_positive_games": int(labels[fitting].sum()),
            "reference_games": int(len(reference_margins)),
            "reference_bands": len(banded_reference),
        },
        "label_basis": f"every game inherits its {platform} account's public status; individual games are not labelled",
        "score_semantics": "held_out_unmarked_reference_game_percentile",
        "validation": summary_metrics(labels[validation], margins_for(validation)),
        "test": metrics,
        "test_by_rating_band": per_band,
        "titled_stress_test": titled_summary,
        "promotion": promotion,
        "feature_gain": [{"feature": name, "gain": float(value)} for name, value in importance],
        "refinement": {
            "rounds": rounds,
            "selected_round": chosen_round,
            "keep_per_round": REFINEMENT_KEEP,
            "note": "A ban labels an account, not a game. Each round keeps the games a flagged account is most unusual in and drops the rest from fitting; the round is chosen on validation.",
        },
        "timing_seconds": {"complete_from_snapshots": time.perf_counter() - started},
        "dataset_sha256": hashlib.sha256(
            json.dumps([m["game_id"] for m in meta], sort_keys=True).encode()
        ).hexdigest(),
        "limitations": [
            "A game inherits its account's status, so a high rank means the game resembles games from flagged accounts, not that this game was assisted.",
            "Games from one account are correlated; the account-clustered interval is the honest one, and it is wider than the per-game interval.",
            "Engine agreement is measured on a handful of sampled positions per game at a bounded node count, not a full-depth review.",
            "Unmarked controls are not verified clean, so the control flag rate is not a true false-positive rate.",
            "One unusual game is ordinary in normal play; this is a screening aid, not evidence.",
        ],
    }
    write_json(output / "game-card.json", game_card)
    return game_card


class GameScorer:
    def __init__(self, directory: Path):
        self.card = read_json(directory / "game-card.json")
        if (
            not self.card
            or self.card.get("feature_version") != FEATURE_VERSION
            or self.card.get("kind") != "game"
        ):
            raise ValueError("Invalid or incompatible game artifact")
        self.norm = lgb.Booster(model_file=str(directory / "norm.txt"))
        self.model = lgb.Booster(model_file=str(directory / "game-classifier.txt"))
        quality = directory / "quality-norm.txt"
        self.quality = lgb.Booster(model_file=str(quality)) if quality.exists() else None

    def blank(self, state, reference=()):
        return {
            "score": None,
            "state": state,
            "model_version": self.card["version"],
            "reference_count": len(reference),
            "contributions": [],
        }

    def score(self, game, engine=None):
        if not game_eligibility(game):
            return self.blank("insufficient_data")
        needs_engine = self.card.get("requires_engine", True)
        reviewed = []
        if needs_engine:
            sampled = game.get("engine_positions") or []
            if len(sampled) < self.card["minimum_engine_positions"]:
                return self.blank("insufficient_data")
            if engine is not None:
                for position in sampled:
                    try:
                        row = analyze_position(engine, position)
                    except Exception:
                        row = None
                    if row:
                        reviewed.append(row)
            if len(reviewed) < self.card["minimum_engine_positions"]:
                return self.blank("engine_unavailable")
        rating = game.get("rating")
        reference = self.card["reference"].get(str(band(rating))) if rating else None
        if not reference or len(reference) < self.card["minimum_reference"]:
            return self.blank("insufficient_reference")
        row = apply_band_norms(
            game_row(game, reviewed, self.norm, self.card["norm_scale"]), rating, self.card["band_norms"]
        )
        row.update(quality_features(reviewed, self.quality, self.card.get("quality_scale")))
        contributions = self.model.predict(
            matrix([row], self.card["features"]), pred_contrib=True, num_threads=MODEL_JOBS
        )[0]
        margin = float(sum(contributions))
        result = self.blank("experimental", reference)
        result["rating_band"] = [band(rating), band(rating) + 399]
        result.update(
            score=round(percentile(margin, reference, self.card.get("percentile_estimator", "midrank")), 1),
            score_interval_95=percentile_interval(margin, reference),
            margin=margin,
            reference_distribution=reference_spread(margin, reference),
            engine_positions=len(reviewed),
            contributions=sorted(
                [
                    {
                        "feature": name,
                        "label": GAME_MODEL_PHRASES.get(name, name.replace("_", " ")),
                        "value": row.get(name),
                        "contribution": float(value),
                    }
                    for name, value in zip(self.card["features"], contributions[:-1])
                ],
                key=lambda item: abs(item["contribution"]),
                reverse=True,
            )[:6],
        )
        return result


def model_summary(scorer):
    if scorer is None:
        return None
    test = scorer.card.get("test", {})
    account = test.get("account_level") or {}
    return {
        "version": scorer.card["version"],
        "pool": scorer.card["pool"],
        "per_game_roc_auc": test.get("roc_auc"),
        "account_worst_game_roc_auc": account.get("roc_auc_worst_game"),
        "operating_points": {
            rate: {
                "flagged_share_of_positive_games": point.get("flagged_share_of_positive_games"),
                "flagged_share_of_control_games": point.get("flagged_share_of_control_games"),
            }
            for rate, point in (test.get("operating_points") or {}).items()
        },
        "note": "Measured on held-out games from accounts the model never saw. A single game's rank is screening context, not evidence.",
    }


def active_game_scorer(pool, platform="chess.com", artifacts=ARTIFACTS):
    active = read_json(artifacts / f"active-game-{platform}-{pool}.json")
    if not active:
        return None
    directory = (artifacts / active["version"]).resolve()
    if directory.parent != artifacts.resolve():
        raise ValueError("Invalid active game artifact path")
    return GameScorer(directory)


def review_engine():
    try:
        return open_engine()
    except (FileNotFoundError, OSError, ValueError):
        return None

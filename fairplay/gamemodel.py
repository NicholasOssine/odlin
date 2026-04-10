from __future__ import annotations

import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np

from .features import (
    FEATURE_VERSION,
    GAME_FEATURES,
    GAME_RESIDUALS,
    game_eligibility,
    game_features,
)
from .ml import (
    MODEL_JOBS,
    band,
    context_matrix,
    game_residual_features,
    label,
    summary_metrics,
)
from .storage import read_json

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
MIN_ENGINE_POSITIONS = 3
MIN_BAND_REFERENCE = 300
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
):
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
    return chosen_round, booster, fitting

from __future__ import annotations

import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from sklearn.cluster import KMeans
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.neighbors import NearestNeighbors
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import QuantileTransformer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fairplay.features import score_eligibility, with_games_recomputed
from fairplay.signals import PATTERNS, form_signals, game_vectors, pattern_signals, tempo_signals
from research import experiments as ex
from research.build_dataset import OUT
from research.table import game_dicts


def features_for(job):
    row, keep, window = job
    games = [g for g in game_dicts(row) if g["id"] in keep]
    if window:
        games = games[-window:]
    snap = {"features": row["features"], "coverage": dict(row["coverage"] or {}), "games": games}
    snap = with_games_recomputed(snap, games)
    return (
        dict(snap["features"]) | form_signals(games) | tempo_signals(games) | pattern_signals(games),
        game_vectors(games),
        score_eligibility(snap),
    )


def attach(rows, name, window=None):
    with open(OUT / f"{name}.pkl", "rb") as handle:
        raw = {r["account_id"]: r for r in pickle.load(handle)}
    owners, crossing = {}, set()
    for row in raw.values():
        for game in row["game_ids"]:
            if owners.setdefault(game, row["account_id"]) != row["account_id"]:
                crossing.add(game)
    jobs = [(raw[r["account_id"]], set(raw[r["account_id"]]["game_ids"]) - crossing, window) for r in rows]
    with Pool(8) as pool:
        for row, (features, sequence, _) in zip(rows, pool.map(features_for, jobs, chunksize=20)):
            row["features"].update(features)
            row["sequence"] = sequence
            row["games_available"] = len(raw[row["account_id"]]["game_ids"])
    return rows


class Resemblance:
    def __init__(self, groups=6, neighbours=60):
        self.groups, self.neighbours = groups, neighbours

    def __call__(self, x, y):
        prepare = make_pipeline(
            SimpleImputer(strategy="median", keep_empty_features=True),
            QuantileTransformer(n_quantiles=200, output_distribution="normal"),
        ).fit(x)
        z = prepare.transform(x)
        clusters = KMeans(self.groups, n_init=10, random_state=0).fit(z[y == 1])
        near = NearestNeighbors(n_neighbors=self.neighbours + 1).fit(z)

        def extra(values, skip_self):
            _, index = near.kneighbors(values)
            index = index[:, 1:] if skip_self else index[:, :-1]
            return np.hstack([clusters.transform(values), y[index].mean(axis=1, keepdims=True)])

        model = LogisticRegression(C=0.02, class_weight="balanced", max_iter=2000).fit(
            np.hstack([z, extra(z, True)]), y
        )
        return lambda values: model.decision_function(
            np.hstack([prepare.transform(values), extra(prepare.transform(values), False)])
        )


def specs(rows):
    everything = ex.CURRENT + ex.TIMING + ex.FORM + ex.TEMPO
    out = {
        "current+patterns": (ex.CURRENT + PATTERNS, ex.linear()),
        "current+patterns lightgbm": (ex.CURRENT + PATTERNS, ex.boosted()),
        "current+form+patterns": (ex.CURRENT + ex.FORM + PATTERNS + ex.GAP, ex.linear()),
        "all+patterns": (everything + PATTERNS + ex.GAP, ex.linear(0.02)),
        "all+patterns blend": (
            everything + PATTERNS + ex.GAP,
            ex.blend(ex.linear(0.02), ex.boosted(), ex.EXTRA_TREES),
        ),
        "resemblance current": (ex.CURRENT, Resemblance()),
        "resemblance current+form+patterns": (ex.CURRENT + ex.FORM + PATTERNS, Resemblance()),
    }
    return out


def prevalence(name):
    rows, _ = ex.load(name)
    attach(rows, name)
    development = ex.split(rows)[0]
    y = np.array([r["label"] for r in development])
    print(name, "closed", int(y.sum()), "unmarked", int((y == 0).sum()))

    def show(title, hit):
        hit = np.asarray(hit)
        closed, clean = hit[y == 1].mean(), hit[y == 0].mean()
        print(
            f"  {title:52s} closed {closed:6.1%}  unmarked {clean:6.1%}  lift {closed / max(clean, 1e-9):4.1f}  closed among matches {y[hit].mean() if hit.any() else 0:5.1%}"
        )

    value = lambda key: np.array(
        [np.nan if r["features"].get(key) is None else r["features"][key] for r in development], dtype=float
    )
    for detector in [
        "flat_game",
        "flat_stretch",
        "metronome",
        "slow_obvious",
        "no_instant",
        "sharp_and_flat",
    ]:
        for share in (0.1, 0.3):
            show(f"{detector} in at least {share:.0%} of games", value(f"{detector}_share") >= share)
    for points in (200, 300, 400):
        show(f"rapid at least {points} above blitz (20+ games each)", value("slow_minus_fast") >= points)
        show(f"blitz at least {points} above rapid (20+ games each)", value("slow_minus_fast") <= -points)
    show("performance 200+ above own rating", value("performance_gap") >= 200)
    show("account under 90 days old", value("account_age_log") <= np.log1p(90))


def run(name, label_specs, window=None):
    rows, _ = ex.load(name)
    attach(rows, name, window)
    ex.add_null_residuals(rows)
    development, reference, _, titled, _ = ex.split(rows)
    y = np.array([r["label"] for r in development])
    for label, spec in label_specs(rows).items():
        folds = []
        for repeat in range(2):
            for train_index, held_index in ex.StratifiedKFold(5, shuffle=True, random_state=repeat).split(
                development, y
            ):
                train, held = [development[i] for i in train_index], [development[i] for i in held_index]
                held_m, ref_m, titled_m = ex.fit_predict(spec, train, [held, reference, titled])
                table_ = ex.peers(reference, ref_m)
                folds.append(
                    ex.measure(
                        held,
                        ex.calibrated_scores(held, held_m, table_, minimum=ex.MIN_REFERENCE),
                        titled,
                        ex.calibrated_scores(titled, titled_m, table_, minimum=ex.MIN_REFERENCE),
                    )
                )
        r = {
            key: float(np.mean([f[key] for f in folds if f[key] is not None]))
            if any(f[key] is not None for f in folds)
            else float("nan")
            for key in folds[0]
        }
        print(
            f"{name} {label:40s} ap {r['ap']:.3f} auc {r['auc']:.3f} r@2% {r['recall_at_2pct_fpr']:.3f} r@10% {r['recall_at_10pct_fpr']:.3f} | 98: {r['recall98']:.3f}/{r['flag98']:.3f} titled {r['titled98']:.3f}",
            flush=True,
        )


if __name__ == "__main__":
    mode, name = sys.argv[1], sys.argv[2]
    if mode == "prevalence":
        prevalence(name)
    elif mode == "cv":
        run(name, specs)
    else:
        for window in (15, 25, 35, 50):
            print(f"--- last {window} games")
            run(
                name,
                lambda rows: {
                    "current": (ex.CURRENT, ex.linear()),
                    "everything": (ex.CURRENT + ex.TIMING + ex.FORM + ex.TEMPO + PATTERNS, ex.linear(0.02)),
                },
                window,
            )

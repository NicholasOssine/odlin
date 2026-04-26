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

from fairplay.features import score_eligibility, with_games_recomputed
from fairplay.signals import form_signals, game_vectors, pattern_signals, tempo_signals
from research.build_dataset import OUT
from research.table import game_dicts

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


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

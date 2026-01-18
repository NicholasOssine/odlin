from __future__ import annotations

import numpy as np

from .features import CONTEXT, FEATURES, RESIDUAL_FEATURES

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

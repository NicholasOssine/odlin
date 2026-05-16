from __future__ import annotations

from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.stats import beta
from sklearn.metrics import average_precision_score, roc_auc_score

from .accountmodel import PatternBlend, feature_row, table
from .features import FEATURE_VERSION, score_eligibility
from .storage import ARTIFACTS, read_json

BAND_WIDTH = 400
MIN_REFERENCE = 100
REFERENCE_COVERAGE = 0.90
MIXED_PERCENTILE = 75
UNUSUAL_PERCENTILE = 98
OPERATING_POINTS = {"0.02": UNUSUAL_PERCENTILE, "0.25": MIXED_PERCENTILE}
CLOSED = "closed:fair_play_violations"
OPEN = {"basic", "premium", "mod", "staff"}
SMOOTH_KNOTS = np.round(np.arange(0.5, 100, 0.5), 1)
SMOOTH_LEVELS = np.concatenate([[0.0], SMOOTH_KNOTS, [100.0]])


def band(rating):
    return int(float(rating) // BAND_WIDTH) * BAND_WIDTH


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


def percentile(margin, reference):
    if len(reference) > 2 and min(reference) != max(reference):
        return float(np.interp(margin, reference_curve(tuple(map(float, reference))), SMOOTH_LEVELS))
    return midrank(margin, reference)


def calibrated_scores(ratings, margins, references):
    scores = []
    for rating, margin in zip(ratings, margins):
        peers = references.get(str(band(rating)), [])
        scores.append(round(percentile(margin, peers), 1) if len(peers) >= MIN_REFERENCE else np.nan)
    return np.asarray(scores, dtype=float)


def reference_coverage(ratings, reference_counts):
    counts = Counter(band(rating) for rating in ratings)
    covered = sum(
        count for value, count in counts.items() if reference_counts.get(str(value), 0) >= MIN_REFERENCE
    )
    return covered / sum(counts.values()) if counts else 0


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


def wilson(values):
    n, successes, z = len(values), int(np.sum(values)), 1.959963984540054
    if not n:
        return None
    center = (successes + z * z / 2) / (n + z * z)
    half = z * np.sqrt(successes * (n - successes) / n + z * z / 4) / (n + z * z)
    return [float(max(0, center - half)), float(min(1, center + half))]


def bootstrap_auc(y, scores, draws=200):
    rng = np.random.default_rng(42)
    samples = [rng.integers(0, len(y), len(y)) for _ in range(draws)]
    values = [roc_auc_score(y[ix], scores[ix]) for ix in samples if len(set(y[ix])) == 2]
    return np.quantile(values, [0.025, 0.975]).tolist()


def operating_point(y, scores, threshold):
    flagged = scores >= threshold
    positives, controls = flagged[y == 1], flagged[y == 0]
    return {
        "threshold": threshold,
        "recall": float(np.mean(positives)) if len(positives) else None,
        "recall_wilson_95": wilson(positives),
        "unmarked_flag_rate": float(np.mean(controls)) if len(controls) else None,
        "unmarked_flag_rate_wilson_95": wilson(controls),
    }


def summary_metrics(y, scores):
    y, scores = np.asarray(y, dtype=int), np.asarray(scores, dtype=float)
    present = np.isfinite(scores)
    missing = int(np.sum(~present))
    y, scores = y[present], scores[present]
    result = {
        "accounts": len(y),
        "positive_proxies": int(y.sum()),
        "unmarked_controls": int((y == 0).sum()),
        "unscored_accounts": missing,
        "operating_points": {
            rate: operating_point(y, scores, threshold) for rate, threshold in OPERATING_POINTS.items()
        },
    }
    if len(set(y)) == 2:
        result["pr_auc"] = float(average_precision_score(y, scores))
        result["roc_auc"] = float(roc_auc_score(y, scores))
        result["roc_auc_bootstrap_95"] = bootstrap_auc(y, scores)
    return result


def validated_rating_bands(metrics):
    supported = []
    for key, values in metrics.items():
        lower = values.get("roc_auc_bootstrap_95", [0])[0]
        if values["positive_proxies"] >= 4 and values["unmarked_controls"] >= 20 and lower > 0.5:
            supported.append(int(key))
    return sorted(supported)


def unscored(state, version=None, **extra):
    return {
        "score": None,
        "state": state,
        "model_version": version,
        "reference_count": 0,
        "contributions": [],
        **extra,
    }


class Scorer:
    def __init__(self, directory: Path):
        self.card = read_json(directory / "model-card.json")
        if not self.card or self.card["feature_version"] != FEATURE_VERSION:
            raise ValueError("Invalid or incompatible scoring artifact")
        self.model = PatternBlend.load(directory)
        self.platform, self.pool = self.card["platform"], self.card["pool"]

    def score(self, snap):
        version = self.card["version"]
        if not score_eligibility(snap):
            return unscored("insufficient_data", version)
        if snap["pool"] != self.pool or snap["platform"] != self.platform:
            return unscored("unsupported_pool", version)
        if snap["account_id"] in self.card["training_accounts"]:
            return unscored("research_cohort_account", version)
        rating_band = band(snap["features"]["rating"])
        limits = [rating_band, rating_band + BAND_WIDTH - 1]
        if rating_band not in self.card["validated_rating_bands"]:
            return unscored("unvalidated_rating_band", version, rating_band=limits)
        reference = self.card["reference"].get(str(rating_band), [])
        if len(reference) < MIN_REFERENCE:
            return unscored("insufficient_reference", version, rating_band=limits)
        names = self.card["feature_names"]
        row = feature_row(snap)
        x = table([row], names)
        margin = float(self.model.margin(x)[0])
        peers = self.card["feature_reference"].get(str(rating_band), {})
        contributions = [
            {
                "feature": name,
                "value": row.get(name),
                "contribution": float(moved),
                "peer_percentile": peer_percentile(row.get(name), peers.get(name, [])),
            }
            for name, moved in zip(names, self.model.contributions(x))
        ]
        return {
            "score": round(percentile(margin, reference), 1),
            "state": "experimental",
            "model_version": version,
            "rating_band": limits,
            "reference_count": len(reference),
            "reference_distribution": reference_spread(margin, reference),
            "contributions": sorted(contributions, key=lambda c: abs(c["contribution"]), reverse=True),
        }


def model_directory(version, artifacts=ARTIFACTS):
    directory = (artifacts / version).resolve()
    if directory.parent != artifacts.resolve():
        raise ValueError("Invalid model version")
    return directory


def active_scorer(pool, platform="chess.com", artifacts=ARTIFACTS):
    active = read_json(artifacts / f"active-{platform}-{pool}.json")
    return Scorer(model_directory(active["version"], artifacts)) if active else None

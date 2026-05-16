from __future__ import annotations

from . import storage
from .ml import BAND_WIDTH, model_directory
from .storage import read_json

PLATFORMS = ("chess.com", "lichess")
POOLS = ("rapid", "blitz")


def active_version(platform, pool):
    active = read_json(storage.ARTIFACTS / f"active-{platform}-{pool}.json")
    return active["version"] if active else None


def active_versions():
    return {platform: {pool: active_version(platform, pool) for pool in POOLS} for platform in PLATFORMS}


def model_summary(card):
    test, titled = card["test"], card["titled_stress_test"]
    bands = card["validated_rating_bands"]

    def rates(rate):
        point = test["operating_points"].get(rate, {})
        stress = titled["operating_points"].get(rate, {})
        return {
            "closed": point.get("recall"),
            "unmarked": point.get("unmarked_flag_rate"),
            "titled": stress.get("unmarked_flag_rate"),
        }

    return {
        "platform": card["platform"],
        "pool": card["pool"],
        "closed_accounts": test["positive_proxies"],
        "unmarked_accounts": test["unmarked_controls"],
        "titled_accounts": titled["accounts"],
        "rating_range": [min(bands), max(bands) + BAND_WIDTH - 1] if bands else None,
        "passed_release_checks": card["promotion"]["eligible"],
        "unusual": rates("0.02"),
        "mixed_or_higher": rates("0.25"),
    }


def active_models():
    versions = [version for pools in active_versions().values() for version in pools.values() if version]
    cards = [
        read_json(model_directory(version, storage.ARTIFACTS) / "model-card.json") for version in versions
    ]
    return [model_summary(card) for card in cards if card]

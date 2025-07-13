from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("FAIRPLAY_DATA", str(REPO_ROOT / "data")))

CONTACT = os.environ.get("FAIRPLAY_CONTACT", "EDIT_ME@example.com")
USER_AGENT = f"fairplay-mvp personal research script (contact: {CONTACT})"
REQUEST_INTERVAL_S = 1.1
MAX_RETRIES = 6
BACKOFF_429_S = 60.0
TIMEOUT_S = 30

OFFLINE = os.environ.get("FAIRPLAY_OFFLINE") == "1"

TIME_CLASSES = {"blitz", "rapid"}
RULES = "chess"
RATED_ONLY = True

TARGET_POSITIVES = 250
CONTROLS_PER_POSITIVE = 5
MAX_STATUS_CHECKS = 12000
SEED_TITLED = ["GM", "IM", "FM"]
SEED_TITLED_SAMPLE = 60
TITLED_CONTROL_SAMPLE = 40
SEED_COUNTRIES = ["IE", "NO", "NZ", "HR"]
SEED_COUNTRY_SAMPLE = 120
HARVEST_MONTHS_BACK = (4, 14)
SEED_MONTHS_PER_PLAYER = 2
CONTROL_ACTIVE_WITHIN_DAYS = 120

MAX_GAMES_PER_PLAYER = 150
MAX_ARCHIVE_MONTHS = 12
MIN_USABLE_GAMES = 15
MIN_CLOCK_GAMES = 8

RATING_BANDS = [(0, 1000), (1000, 1400), (1400, 1800), (1800, 2100), (2100, 4000)]
MIN_BAND_CONTROLS = 30

ENGINE_NODES = 50_000
ENGINE_MULTIPV = 2
ENGINE_POSITIONS_PER_GAME = 10
ENGINE_MAX_GAMES = 40
STOCKFISH_PATH = os.environ.get("STOCKFISH_PATH", "")

MODEL_VERSION = "0.1.0"
MODEL_DIR = DATA_DIR / "model"
FEATURES_DIR = DATA_DIR / "features"
REPORTS_DIR = DATA_DIR / "reports"


def band_of(rating) -> str:
    try:
        r = float(rating)
    except (TypeError, ValueError):
        return "unknown"
    for lo, hi in RATING_BANDS:
        if lo <= r < hi:
            return f"{lo}-{hi}"
    return "unknown"

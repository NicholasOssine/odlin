from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("FAIRPLAY_DATA", ROOT / "data"))
ARTIFACTS = Path(os.environ.get("FAIRPLAY_ARTIFACTS", ROOT / "artifacts"))
IO_LOCK = threading.RLock()


def read_json(path: Path, default=None):
    with IO_LOCK:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(value, allow_nan=False, indent=2), encoding="utf-8")
    with IO_LOCK:
        for attempt in range(20):
            try:
                tmp.replace(path)
                break
            except PermissionError:
                if attempt == 19:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(0.05)

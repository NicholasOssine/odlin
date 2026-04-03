from __future__ import annotations

import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("FAIRPLAY_DATA", ROOT / "data"))
ARTIFACTS = Path(os.environ.get("FAIRPLAY_ARTIFACTS", ROOT / "artifacts"))
IO_LOCK = threading.RLock()
LOCK_ATTEMPTS = 60
LOCK_PAUSE = 0.05


def read_json(path: Path, default=None):
    with IO_LOCK:
        for attempt in range(LOCK_ATTEMPTS):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return default
            except PermissionError:
                if attempt == LOCK_ATTEMPTS - 1:
                    raise
                time.sleep(LOCK_PAUSE)


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(value, allow_nan=False, indent=2), encoding="utf-8")
    with IO_LOCK:
        for attempt in range(LOCK_ATTEMPTS):
            try:
                tmp.replace(path)
                break
            except PermissionError:
                if attempt == LOCK_ATTEMPTS - 1:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(LOCK_PAUSE)


@contextmanager
def process_lock(path: Path, timeout=30):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        deadline = time.monotonic() + timeout
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise TimeoutError("Another collection is busy. Retry shortly.")
                time.sleep(0.1)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_UN)

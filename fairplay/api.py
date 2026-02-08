from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from .storage import ARTIFACTS, read_json

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    app.state.executor = ThreadPoolExecutor(max_workers=2)
    app.state.pending = set()
    app.state.lock = threading.Lock()
    yield
    app.state.executor.shutdown(wait=True, cancel_futures=True)


app = FastAPI(title="Fairplay Lab", version="0.1.0", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(http://(localhost|127\.0\.0\.1):3000|chrome-extension://[a-p]{32})$",
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


def model_status(pool):
    active = read_json(ARTIFACTS / f"active-{pool}.json")
    return active["version"] if active else None


@app.get("/api/health")
def health():
    return {"status": "ok", "local_only": True, "models": {p: model_status(p) for p in ["rapid", "blitz"]}}

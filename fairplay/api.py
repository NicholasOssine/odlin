from __future__ import annotations

import hashlib
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .chesscom import ChessCom, SourceError, normalize_username
from .features import snapshot
from .lichess import Lichess
from .lichess import normalize_username as normalize_lichess
from .ml import active_scorer
from .reports import build_report, pool_rank, pool_summary
from .storage import ARTIFACTS, DATA, read_json, write_json

logger = logging.getLogger(__name__)
POOLS = ["rapid", "blitz"]
PLATFORMS = ["chess.com", "lichess"]
SOURCES = {"chess.com": ChessCom, "lichess": Lichess}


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


@app.middleware("http")
async def local_requests(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method == "POST" and origin:
        parsed = urlparse(origin)
        if not (
            parsed.scheme == "chrome-extension"
            or (
                parsed.scheme == "http"
                and parsed.hostname in {"localhost", "127.0.0.1"}
                and parsed.port == 3000
            )
        ):
            return JSONResponse(
                {"detail": "Only the local workspace and extension can create jobs."}, status_code=403
            )
    if int(request.headers.get("content-length", "0")) > 4096:
        return JSONResponse({"detail": "Request exceeds the local API budget."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


class AnalysisRequest(BaseModel):
    username: str = Field(min_length=2, max_length=150)
    pool: Literal["rapid", "blitz"] | None = None
    platform: Literal["chess.com", "lichess"] = "chess.com"


def model_status(pool, platform="chess.com"):
    active = read_json(ARTIFACTS / f"active-{platform}-{pool}.json")
    return active["version"] if active else None


@app.get("/api/health")
def health():
    return {"status": "ok", "local_only": True, "models": {p: model_status(p) for p in POOLS}}


def account_report(history, pool=None, platform="chess.com"):
    built = [
        build_report(snapshot(history, candidate), active_scorer(candidate, platform))
        for candidate in ([pool] if pool else POOLS)
    ]
    report = max(built, key=pool_rank)
    report["pools"] = [pool_summary(r, r is report) for r in built]
    return report


def run_job(job_id, username, pool, platform):
    path = DATA / "jobs" / f"{job_id}.json"
    try:
        write_json(
            path,
            {
                "job_id": job_id,
                "status": "pending",
                "message": "Fetching bounded public history…",
                "created_at": time.time(),
            },
        )
        report = account_report(SOURCES[platform]().history(username), pool, platform)
        report["report_id"] = job_id
        write_json(path, {"job_id": job_id, "status": "ready", "report": report, "created_at": time.time()})
    except SourceError as exc:
        write_json(
            path,
            {
                "job_id": job_id,
                "status": "error",
                "code": exc.code,
                "message": str(exc),
                "created_at": time.time(),
            },
        )
    except Exception:
        logger.exception("Analysis failed for job %s", job_id)
        write_json(
            path,
            {
                "job_id": job_id,
                "status": "error",
                "code": "analysis_failed",
                "message": "The history could not be analyzed. Check the local service log and retry.",
                "created_at": time.time(),
            },
        )
    finally:
        with app.state.lock:
            app.state.pending.discard(job_id)


@app.post("/api/analyses")
def analyze(payload: AnalysisRequest):
    try:
        username = (
            normalize_lichess(payload.username)
            if payload.platform == "lichess"
            else normalize_username(payload.username)
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    key = ":".join(
        [
            payload.platform,
            username,
            payload.pool or "auto",
            *(str(model_status(p, payload.platform)) for p in POOLS),
            "v3",
        ]
    )
    job_id = hashlib.sha256(key.encode()).hexdigest()[:32]
    with app.state.lock:
        cached = read_json(DATA / "jobs" / f"{job_id}.json")
        if cached and cached["status"] == "ready" and time.time() - cached["created_at"] < 3600:
            return cached
        if job_id in app.state.pending:
            return JSONResponse({"job_id": job_id, "status": "pending"}, status_code=202)
        if len(app.state.pending) >= 8:
            raise HTTPException(429, "Local analysis queue is full. Retry shortly.")
        app.state.pending.add(job_id)
        write_json(
            DATA / "jobs" / f"{job_id}.json",
            {"job_id": job_id, "status": "pending", "created_at": time.time()},
        )
        app.state.executor.submit(run_job, job_id, username, payload.pool, payload.platform)
    return JSONResponse({"job_id": job_id, "status": "pending"}, status_code=202)


@app.get("/api/analyses/{job_id}")
def job(job_id: str):
    import re

    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        raise HTTPException(404, "Unknown report")
    result = read_json(DATA / "jobs" / f"{job_id}.json")
    if not result:
        raise HTTPException(404, "Unknown report")
    if result["status"] == "pending" and job_id not in app.state.pending:
        return dict(
            result,
            status="error",
            code="interrupted",
            message="The service restarted during collection. Submit the account again to resume from cached data.",
        )
    return result

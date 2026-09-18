from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import accounts, chesscom, database, lichess, storage
from .chesscom import ChessCom
from .features import snapshot
from .lichess import Lichess
from .ml import active_scorer
from .reports import account_report, build_report
from .source import SourceError
from .storage import write_json
from .suggestions import username_suggestions
from .validation import POOLS, active_models, active_version, active_versions

logger = logging.getLogger(__name__)
SOURCES = {"chess.com": ChessCom, "lichess": Lichess}
NORMALIZE = {"chess.com": chesscom.normalize_username, "lichess": lichess.normalize_username}
LIVE_LOCK_TIMEOUT = 150
REPORT_VERSION = "1"
REPORT_LIFETIME = 3600
QUEUE_LIMIT = 8
BUG_REPORTS_PER_DAY = 5
MAX_BODY = 4096


@asynccontextmanager
async def lifespan(app):
    database.initialize(storage.DATA)
    app.state.executor = ThreadPoolExecutor(max_workers=2)
    app.state.pending = set()
    app.state.lock = threading.Lock()
    yield
    app.state.executor.shutdown(wait=True, cancel_futures=True)


def allowed_origins():
    configured = os.environ.get("FAIRPLAY_ALLOWED_ORIGINS", "").split(",")
    return [origin.strip().rstrip("/") for origin in configured if origin.strip()]


app = FastAPI(title="Odlin", version="1.0.0", lifespan=lifespan)
app.include_router(accounts.router)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost", urlparse(accounts.site_url()).hostname],
)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|chrome-extension://[a-p]{32})$",
    allow_origins=allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


def trusted_origin(origin, host):
    parsed = urlparse(origin)
    return (
        parsed.netloc.lower() == host.lower()
        or origin.rstrip("/") in allowed_origins()
        or parsed.hostname in {"localhost", "127.0.0.1"}
        or parsed.scheme == "chrome-extension"
    )


@app.middleware("http")
async def secure_requests(request: Request, call_next):
    origin = request.headers.get("origin")
    changes = request.method in {"POST", "PUT", "PATCH", "DELETE"}
    if changes and origin and not trusted_origin(origin, request.headers.get("host", "")):
        return JSONResponse({"detail": "This request did not come from the Odlin website."}, status_code=403)
    if int(request.headers.get("content-length", "0")) > MAX_BODY:
        return JSONResponse({"detail": "This request is too large."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


def job_path(job_id):
    return storage.DATA / "jobs" / f"{job_id}.json"


def write_job(job_id, status, **fields):
    write_json(job_path(job_id), {"job_id": job_id, "status": status, "created_at": time.time(), **fields})


def report_for_pool(history, pool, platform):
    snap = snapshot(history, pool)
    try:
        return build_report(snap, active_scorer(pool, platform, storage.ARTIFACTS))
    except Exception:
        logger.exception("Scoring failed for %s %s", platform, pool)
        return build_report(snap)


def analyze_account(username, platform):
    with SOURCES[platform]() as source:
        source.lock_timeout = LIVE_LOCK_TIMEOUT
        history = source.history(username)
    return account_report([report_for_pool(history, pool, platform) for pool in POOLS])


def run_job(job_id, username, platform):
    try:
        write_job(job_id, "ready", report={**analyze_account(username, platform), "report_id": job_id})
    except SourceError as exc:
        suggestions = username_suggestions(username, platform) if exc.code == "not_found" else []
        message = "User not found." if suggestions else str(exc)
        write_job(job_id, "error", code=exc.code, message=message, suggestions=suggestions)
    except TimeoutError:
        write_job(job_id, "error", code="busy", message="The service is busy. Try again in a minute.")
    except Exception:
        logger.exception("Analysis %s failed", job_id)
        message = f"We couldn't finish this report. If it keeps happening, share reference {job_id[:8]}."
        write_job(job_id, "error", code="analysis_failed", message=message)
    finally:
        with app.state.lock:
            app.state.pending.discard(job_id)


class AnalysisRequest(BaseModel):
    username: str = Field(min_length=2, max_length=150)
    platform: Literal["chess.com", "lichess"] = "chess.com"


@app.post("/api/analyses")
def analyze(payload: AnalysisRequest, request: Request):
    platform = payload.platform
    try:
        username = NORMALIZE[platform](payload.username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    versions = [str(active_version(platform, pool)) for pool in POOLS]
    key = ":".join([platform, username, *versions, REPORT_VERSION])
    job_id = hashlib.sha256(key.encode()).hexdigest()[:32]
    pending = JSONResponse({"job_id": job_id, "status": "pending"}, status_code=202)
    user = accounts.current_user(request)
    with app.state.lock:
        cached = storage.read_json(job_path(job_id))
        ready = (
            cached and cached["status"] == "ready" and time.time() - cached["created_at"] < REPORT_LIFETIME
        )
        running = job_id in app.state.pending
        if not ready and not running and len(app.state.pending) >= QUEUE_LIMIT:
            raise HTTPException(429, "The analysis queue is full. Retry shortly.")
        accounts.scan_allowance(request, user, f"player:{platform}:{username}")
        if ready:
            return cached
        if not running:
            app.state.pending.add(job_id)
            write_job(job_id, "pending")
            app.state.executor.submit(run_job, job_id, username, platform)
    return pending


@app.get("/api/analyses/{job_id}")
def job(job_id: str):
    result = storage.read_json(job_path(job_id)) if re.fullmatch(r"[a-f0-9]{32}", job_id) else None
    if not result:
        raise HTTPException(404, "Unknown report")
    if result["status"] == "pending" and job_id not in app.state.pending:
        return dict(result, status="error", message="The service restarted. Submit the account again.")
    return result


@app.get("/api/health")
def health():
    return {"status": "ok", "models": active_versions()}


@app.get("/api/validation")
def validation():
    return {"models": active_models()}


class BugReport(BaseModel):
    message: str = Field(min_length=10, max_length=2000)
    email: str = Field(default="", max_length=200)
    page: str = Field(default="", max_length=200)


@app.post("/api/bug-reports")
def report_bug(payload: BugReport, request: Request):
    message = payload.message.strip()
    if len(message) < 10:
        raise HTTPException(422, "Tell us a little more about what went wrong.")
    day = int(time.time()) // 86400
    subject = f"bug:{accounts.guest_subject(request, day)}"
    if database.scan_usage(storage.DATA, day, subject, BUG_REPORTS_PER_DAY, uuid.uuid4().hex) is None:
        raise HTTPException(429, "You’ve sent several reports today. Please try again tomorrow.")
    page = payload.page.split("?")[0]
    entry = {"at": time.time(), "message": message, "email": payload.email.strip(), "page": page}
    with app.state.lock, (storage.DATA / "bug-reports.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps(entry) + "\n")
    return {"ok": True}

from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from . import database
from .chesscom import ChessCom, SourceError, normalize_username
from .features import snapshot
from .gamelab import build_game_report, engine_path, load_game, normalize_game_reference, platform_of
from .gamemodel import active_game_scorer
from .lichess import Lichess
from .lichess import normalize_username as normalize_lichess
from .ml import active_scorer
from .reports import build_report, pool_rank, pool_summary
from .storage import ARTIFACTS, DATA, read_json, write_json

logger = logging.getLogger(__name__)
POOLS = ["rapid", "blitz"]
PLATFORMS = ["chess.com", "lichess"]
SOURCES = {"chess.com": ChessCom, "lichess": Lichess}
ARCHIVE_SEARCH_MONTHS = 36
LIVE_LOCK_TIMEOUT = 150


@asynccontextmanager
async def lifespan(app):
    database.initialize(DATA)
    app.state.executor = ThreadPoolExecutor(max_workers=2)
    app.state.pending = set()
    app.state.lock = threading.Lock()
    yield
    app.state.executor.shutdown(wait=True, cancel_futures=True)


app = FastAPI(title="FoulPlay.ai", version="0.2.0", lifespan=lifespan)
public_host = urlparse(os.environ.get("FAIRPLAY_PUBLIC_URL", "http://127.0.0.1:3000")).hostname
allowed_hosts = ["127.0.0.1", "localhost", "testserver", *(public_host and [public_host] or [])]
app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(dict.fromkeys(allowed_hosts)))
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|chrome-extension://[a-p]{32})$",
    allow_origins=[
        origin.strip()
        for origin in os.environ.get("FAIRPLAY_ALLOWED_ORIGINS", "").split(",")
        if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def secure_requests(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and origin:
        parsed = urlparse(origin)
        same_origin = parsed.netloc.lower() == request.headers.get("host", "").lower()
        configured = origin.rstrip("/") in {
            x.strip().rstrip("/")
            for x in os.environ.get("FAIRPLAY_ALLOWED_ORIGINS", "").split(",")
            if x.strip()
        }
        local = parsed.hostname in {"localhost", "127.0.0.1"}
        extension = parsed.scheme == "chrome-extension"
        if not (same_origin or configured or local or extension):
            return JSONResponse(
                {"detail": "This request did not come from the FoulPlay.ai website."}, status_code=403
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


class GameRequest(BaseModel):
    url: str = Field(min_length=6, max_length=300)
    username: str | None = Field(default=None, max_length=150)
    engine: bool = False


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    display_name: str | None = Field(default=None, min_length=2, max_length=50)


SESSION_COOKIE = "fairplay_session"


def current_user(request: Request):
    return database.session_user(DATA, request.cookies.get(SESSION_COOKIE))


def require_user(request: Request):
    user = current_user(request)
    if not user:
        raise HTTPException(401, "Log in to continue.")
    return user


def user_payload(user):
    return database.public_user(user, database.linked_accounts(DATA, user["id"]))


def set_session(response: JSONResponse, user_id: str):
    token = database.create_session(DATA, user_id)
    secure = os.environ.get("FAIRPLAY_PUBLIC_URL", "").lower().startswith("https://")
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=database.SESSION_DAYS * 86400,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    return response


@app.post("/api/auth/signup")
def signup(payload: Credentials):
    if payload.display_name is None:
        raise HTTPException(422, "A display name is required.")
    try:
        user = database.create_user(DATA, payload.email, payload.password, payload.display_name)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return set_session(JSONResponse({"user": user_payload(user)}), user["id"])


@app.post("/api/auth/login")
def login(payload: Credentials):
    user = database.authenticate(DATA, payload.email, payload.password)
    if not user:
        raise HTTPException(401, "Email or password is incorrect.")
    return set_session(JSONResponse({"user": user_payload(user)}), user["id"])


@app.post("/api/auth/logout")
def logout(request: Request):
    database.delete_session(DATA, request.cookies.get(SESSION_COOKIE))
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="lax")
    return response


@app.get("/api/auth/me")
def me(request: Request):
    user = current_user(request)
    return {"user": user_payload(user) if user else None}


def provider_config(provider: str):
    if provider == "lichess":
        return {
            "client_id": os.environ.get("FAIRPLAY_LICHESS_CLIENT_ID"),
            "authorize": "https://lichess.org/oauth",
            "token": "https://lichess.org/api/token",
            "scope": "",
        }
    if provider == "chess.com":
        return {
            "client_id": os.environ.get("FAIRPLAY_CHESSCOM_CLIENT_ID"),
            "authorize": "https://oauth.chess.com/authorize",
            "token": "https://oauth.chess.com/token",
            "scope": "openid profile",
        }
    raise HTTPException(404, "Unknown chess platform.")


@app.get("/api/accounts/providers")
def account_providers():
    return {
        provider: {
            "available": bool(provider_config(provider)["client_id"]),
            "requires_approval": provider == "chess.com",
        }
        for provider in PLATFORMS
    }


@app.get("/api/accounts/{provider}/start")
def oauth_start(provider: str, request: Request):
    user = require_user(request)
    config = provider_config(provider)
    if not config["client_id"]:
        note = (
            "Chess.com must approve this site and issue an OAuth client ID first."
            if provider == "chess.com"
            else "Set FAIRPLAY_LICHESS_CLIENT_ID before publishing."
        )
        raise HTTPException(503, note)
    base = os.environ.get("FAIRPLAY_PUBLIC_URL", "http://127.0.0.1:3000").rstrip("/")
    redirect_uri = f"{base}/api/accounts/{provider}/callback"
    state, verifier = database.create_oauth_state(DATA, user["id"], provider, redirect_uri)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urlencode(
        {
            "response_type": "code",
            "client_id": config["client_id"],
            "redirect_uri": redirect_uri,
            "scope": config["scope"],
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return RedirectResponse(f"{config['authorize']}?{query}", status_code=302)


@app.get("/api/accounts/{provider}/callback")
def oauth_callback(provider: str, request: Request, state: str = "", code: str = "", error: str = ""):
    base = os.environ.get("FAIRPLAY_PUBLIC_URL", "http://127.0.0.1:3000").rstrip("/")
    if error or not state or not code:
        return RedirectResponse(f"{base}/account?error=permission_declined", status_code=302)
    pending = database.consume_oauth_state(DATA, state, provider)
    if not pending:
        return RedirectResponse(f"{base}/account?error=expired_link", status_code=302)
    config = provider_config(provider)
    try:
        token_response = httpx.post(
            config["token"],
            data={
                "grant_type": "authorization_code",
                "client_id": config["client_id"],
                "redirect_uri": pending["redirect_uri"],
                "code": code,
                "code_verifier": pending["verifier"],
            },
            timeout=15,
            follow_redirects=False,
        )
        token_response.raise_for_status()
        token = token_response.json().get("access_token")
        if not token:
            raise ValueError("Provider did not return an access token.")
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if provider == "lichess":
            profile_response = httpx.get(
                "https://lichess.org/api/account", headers=headers, timeout=15, follow_redirects=False
            )
        else:
            endpoint = os.environ.get("FAIRPLAY_CHESSCOM_USERINFO_URL", "https://oauth.chess.com/userinfo")
            profile_response = httpx.get(endpoint, headers=headers, timeout=15, follow_redirects=False)
        profile_response.raise_for_status()
        profile = profile_response.json()
        username = profile.get("username") or profile.get("preferred_username") or profile.get("name")
        provider_id = profile.get("id") or profile.get("sub") or username
        if not username or not provider_id:
            raise ValueError("Provider profile did not identify an account.")
        database.link_account(
            DATA,
            pending["user_id"],
            provider,
            str(provider_id),
            str(username),
            profile.get("avatar") or profile.get("picture"),
        )
    except (httpx.HTTPError, ValueError, sqlite3.IntegrityError):
        logger.exception("OAuth callback failed for %s", provider)
        return RedirectResponse(f"{base}/account?error=link_failed", status_code=302)
    return RedirectResponse(f"{base}/account?linked={provider}", status_code=302)


@app.delete("/api/accounts/{provider}")
def remove_linked_account(provider: str, request: Request):
    user = require_user(request)
    provider_config(provider)
    database.unlink_account(DATA, user["id"], provider)
    return {"ok": True}


@app.get("/api/me/reports")
def saved_reports(request: Request):
    user = require_user(request)
    return {"reports": database.reports(DATA, user["id"])}


@app.get("/api/me/reports/{report_id}")
def get_saved_report(report_id: str, request: Request):
    user = require_user(request)
    if not re.fullmatch(r"[a-f0-9]{32}", report_id):
        raise HTTPException(404, "Unknown report")
    report = database.saved_report(DATA, user["id"], report_id)
    if not report:
        raise HTTPException(404, "Unknown saved report")
    return {"report": report}


@app.post("/api/me/reports/{report_id}")
def save_report(report_id: str, request: Request):
    user = require_user(request)
    if not re.fullmatch(r"[a-f0-9]{32}", report_id):
        raise HTTPException(404, "Unknown report")
    result = read_json(DATA / "jobs" / f"{report_id}.json") or {}
    report = result.get("report") if result.get("status") == "ready" else None
    if not report or not report.get("username") or report.get("platform") not in PLATFORMS:
        raise HTTPException(404, "Unknown report")
    database.save_report(DATA, user["id"], report_id, report)
    return {"ok": True}


@app.delete("/api/me/reports")
def delete_saved_reports(request: Request):
    user = require_user(request)
    database.clear_reports(DATA, user["id"])
    return {"ok": True}


def model_status(pool, platform="chess.com"):
    active = read_json(ARTIFACTS / f"active-{platform}-{pool}.json")
    return active["version"] if active else None


def game_model_status(pool, platform="chess.com"):
    active = read_json(ARTIFACTS / f"active-game-{platform}-{pool}.json")
    return active["version"] if active else None


def edit_distance(left, right):
    previous = list(range(len(right) + 1))
    before_previous = None
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            value = min(current[j - 1] + 1, previous[j] + 1, previous[j - 1] + (a != b))
            if before_previous is not None and i > 1 and j > 1 and a == right[j - 2] and left[i - 2] == b:
                value = min(value, before_previous[j - 2] + 1)
            current.append(value)
        before_previous, previous = previous, current
    return previous[-1]


def known_usernames(platform):
    names = set()
    platform_hint = "lichess" if platform == "lichess" else ""
    for directory in DATA.glob("*snapshots*"):
        if (
            not directory.is_dir()
            or (platform_hint and platform_hint not in directory.name.lower())
            or (not platform_hint and "lichess" in directory.name.lower())
        ):
            continue
        for path in directory.glob("*.json"):
            name = re.sub(r"-(?:rapid|blitz)$", "", path.stem, flags=re.I)
            if re.fullmatch(r"[a-zA-Z0-9_-]{2,50}", name):
                names.add(name.lower())
    for path in (DATA / "jobs").glob("*.json"):
        report = (read_json(path) or {}).get("report") or {}
        if report.get("platform") == platform and report.get("username"):
            names.add(str(report["username"]).lower())
    return names


def username_suggestions(username, platform, limit=3):
    live = live_username_suggestions(username, platform, limit)
    threshold = max(1, min(3, len(username) // 4))
    ranked = sorted(
        (edit_distance(username, candidate), candidate)
        for candidate in known_usernames(platform)
        if candidate != username
    )
    local = [candidate for distance, candidate in ranked if distance <= threshold]
    return list(dict.fromkeys([*live, *local]))[:limit]


def typo_candidates(username, limit=120):
    keyboard = {
        "q": "wa",
        "w": "qase",
        "e": "wsdr",
        "r": "edft",
        "t": "rfgy",
        "y": "tghu",
        "u": "yhji",
        "i": "ujko",
        "o": "iklp",
        "p": "ol",
        "a": "qwsz",
        "s": "awedxz",
        "d": "serfcx",
        "f": "drtgvc",
        "g": "ftyhbv",
        "h": "gyujbn",
        "j": "huikmn",
        "k": "jiolm",
        "l": "kop",
        "z": "asx",
        "x": "zsdc",
        "c": "xdfv",
        "v": "cfgb",
        "b": "vghn",
        "n": "bhjm",
        "m": "njk",
    }
    likely_insertions = "aeiou0123456789_-"
    values = []
    values.extend(username[:i] + username[i + 1 :] for i in range(len(username)))
    values.extend(
        username[:i] + username[i + 1] + username[i] + username[i + 2 :] for i in range(len(username) - 1)
    )
    for i, char in enumerate(username):
        values.extend(
            username[:i] + replacement + username[i + 1 :]
            for replacement in keyboard.get(char, "")
            if replacement != char
        )
    for i in range(len(username) + 1):
        values.extend(username[:i] + char + username[i:] for char in likely_insertions)
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789_-"
    for replacement in alphabet:
        values.extend(
            username[:i] + replacement + username[i + 1 :]
            for i in range(len(username))
            if username[i] != replacement
        )
    return [value for value in dict.fromkeys(values) if 2 <= len(value) <= 50][:limit]


def live_username_suggestions(username, platform, limit=3):
    headers = {"User-Agent": "FairplayLab/0.1 (username correction)", "Accept": "application/json"}
    if platform == "lichess":
        try:
            response = httpx.get(
                "https://lichess.org/api/player/autocomplete",
                params={"term": username, "object": "true"},
                headers=headers,
                timeout=8,
                follow_redirects=False,
            )
            payload = response.json() if response.status_code == 200 else {}
            rows = payload.get("result", payload if isinstance(payload, list) else [])
            names = [
                str(row.get("name") or row.get("username") or row.get("id", "")).lower()
                for row in rows
                if isinstance(row, dict)
            ]
            ranked = sorted(
                (edit_distance(username, name), name) for name in names if name and name != username
            )
            return [name for distance, name in ranked if distance <= max(2, len(username) // 4)][:limit]
        except (httpx.HTTPError, ValueError, TypeError):
            return []

    candidates = typo_candidates(username)

    def verify(candidate):
        try:
            response = httpx.get(
                f"https://api.chess.com/pub/player/{candidate}",
                headers=headers,
                timeout=5,
                follow_redirects=False,
            )
            if response.status_code == 200:
                profile = response.json()
                found = str(profile.get("username", candidate)).lower()
                return (found, profile) if found != username else None
        except (httpx.HTTPError, ValueError, TypeError):
            pass
        return None

    with ThreadPoolExecutor(max_workers=8) as executor:
        found = [result for result in executor.map(verify, candidates) if result]
    ranked = sorted(
        found,
        key=lambda item: (
            edit_distance(username, item[0]),
            -bool(item[1].get("verified")),
            -bool(item[1].get("title")),
            -int(item[1].get("followers") or 0),
            -int(item[1].get("last_online") or 0),
        ),
    )
    return list(dict.fromkeys(candidate for candidate, _ in ranked))[:limit]


@app.get("/api/health")
def health():
    models = {platform: {pool: model_status(pool, platform) for pool in POOLS} for platform in PLATFORMS}
    game_models = {
        platform: {pool: game_model_status(pool, platform) for pool in POOLS} for platform in PLATFORMS
    }
    return {
        "status": "ok",
        "database": "ready",
        "models": models,
        "game_models": game_models,
        "engine": bool(engine_path()),
    }


def account_report(history, pool=None, platform="chess.com"):
    built = [
        build_report(snapshot(history, candidate), active_scorer(candidate, platform))
        for candidate in ([pool] if pool else POOLS)
    ]
    report = max(built, key=pool_rank)
    report["pools"] = [pool_summary(r, r is report) for r in built]
    report["trajectory_by_pool"] = {r["pool"]: r.get("trajectory_candidates", {}) for r in built}
    gains = {
        r["pool"]: next(
            (item.get("value") for item in r.get("evidence", []) if item.get("key") == "rating_gain"), None
        )
        for r in built
    }
    report["cross_pool_rating_gain_gap"] = (
        gains.get("rapid") - gains.get("blitz")
        if None not in (gains.get("rapid"), gains.get("blitz"))
        else None
    )
    return report


def live_source(platform):
    source = SOURCES[platform]()
    source.lock_timeout = LIVE_LOCK_TIMEOUT
    return source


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
        retrieval_pool = pool
        history = live_source(platform).history(
            username,
            months=ARCHIVE_SEARCH_MONTHS,
            target_pool=retrieval_pool,
            target_games=50,
        )
        report = account_report(history, pool, platform)
        report["report_id"] = job_id
        write_json(path, {"job_id": job_id, "status": "ready", "report": report, "created_at": time.time()})
    except SourceError as exc:
        suggestions = username_suggestions(username, platform) if exc.code == "not_found" else []
        message = "User not found." if suggestions else str(exc)
        write_json(
            path,
            {
                "job_id": job_id,
                "status": "error",
                "code": exc.code,
                "message": message,
                "suggestions": suggestions,
                "created_at": time.time(),
            },
        )
    except TimeoutError:
        write_json(
            path,
            {
                "job_id": job_id,
                "status": "error",
                "code": "busy",
                "message": "Background data collection is keeping the connection busy. Try again in a minute.",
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
            "v10",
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


def run_game_job(job_id, url, username, engine):
    path = DATA / "jobs" / f"{job_id}.json"
    try:
        write_json(
            path,
            {
                "job_id": job_id,
                "status": "pending",
                "message": "Reading the game…",
                "created_at": time.time(),
            },
        )
        platform, raw, _ = load_game(url, username or None)
        pool = raw.get("time_class")
        report = build_game_report(
            raw,
            platform,
            scorer=active_game_scorer(pool, platform) if pool in POOLS else None,
            engine=engine,
            viewer=username,
        )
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
    except ValueError as exc:
        write_json(
            path,
            {
                "job_id": job_id,
                "status": "error",
                "code": "invalid_url",
                "message": str(exc),
                "created_at": time.time(),
            },
        )
    except TimeoutError:
        write_json(
            path,
            {
                "job_id": job_id,
                "status": "error",
                "code": "busy",
                "message": "Background data collection is keeping the connection busy. Try again in a minute.",
                "created_at": time.time(),
            },
        )
    except Exception:
        logger.exception("Game analysis failed for job %s", job_id)
        write_json(
            path,
            {
                "job_id": job_id,
                "status": "error",
                "code": "analysis_failed",
                "message": "The game could not be analyzed. Check the local service log and retry.",
                "created_at": time.time(),
            },
        )
    finally:
        with app.state.lock:
            app.state.pending.discard(job_id)


@app.post("/api/games")
def analyze_game(payload: GameRequest, request: Request):
    try:
        normalized_url = normalize_game_reference(payload.url)
        platform = platform_of(normalized_url)
        username = normalize_username(payload.username) if payload.username else ""
        if not username:
            user = current_user(request)
            linked = database.linked_accounts(DATA, user["id"]) if user else []
            username = next(
                (account["username"] for account in linked if account["provider"] == platform), ""
            )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    key = ":".join(
        [
            platform,
            normalized_url,
            username,
            "engine" if payload.engine else "quiet",
            *(str(game_model_status(p, platform)) for p in POOLS),
            "g3",
        ]
    )
    job_id = hashlib.sha256(key.encode()).hexdigest()[:32]
    with app.state.lock:
        cached = read_json(DATA / "jobs" / f"{job_id}.json")
        if cached and cached["status"] == "ready" and time.time() - cached["created_at"] < 86400:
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
        app.state.executor.submit(run_game_job, job_id, normalized_url, username, payload.engine)
    return JSONResponse({"job_id": job_id, "status": "pending"}, status_code=202)


@app.get("/api/games/{job_id}")
@app.get("/api/analyses/{job_id}")
def job(job_id: str):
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

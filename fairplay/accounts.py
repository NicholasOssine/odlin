from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import sqlite3
import time
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from . import database, mail, storage

logger = logging.getLogger(__name__)
router = APIRouter()
SESSION_COOKIE = "odlin_session"
GUEST_SCANS, ACCOUNT_SCANS = 3, 25
GOOGLE_STATE_COOKIE = "odlin_google_state"
GOOGLE_RETURNS = {"/", "/account"}
REPORT_ID = re.compile(r"[a-f0-9]{32}")


def site_url():
    return os.environ.get("FAIRPLAY_PUBLIC_URL", "http://127.0.0.1:3000").rstrip("/")


class NewAccount(BaseModel):
    username: str = Field(min_length=3, max_length=20)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class Credentials(BaseModel):
    identifier: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class RecoveryRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class PasswordReset(RecoveryRequest):
    code: str = Field(min_length=6, max_length=12)
    password: str = Field(min_length=1, max_length=256)


def current_user(request: Request):
    return database.session_user(storage.DATA, request.cookies.get(SESSION_COOKIE))


def require_user(request: Request):
    user = current_user(request)
    if not user:
        raise HTTPException(401, "Log in to continue.")
    return user


def user_payload(user):
    return database.public_user(user, database.linked_accounts(storage.DATA, user["id"]))


def set_session(response: JSONResponse, user_id: str):
    token = database.create_session(storage.DATA, user_id)
    secure = site_url().startswith("https://")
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


def announce_signup(tasks: BackgroundTasks, user, method: str):
    tasks.add_task(
        mail.notify_signup,
        storage.DATA,
        user["username"],
        user["email"],
        method,
        database.account_count(storage.DATA),
    )


@router.post("/api/auth/signup")
def signup(payload: NewAccount, tasks: BackgroundTasks):
    try:
        user = database.create_user(storage.DATA, payload.email, payload.password, payload.username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    announce_signup(tasks, user, "username and password")
    return set_session(JSONResponse({"user": user_payload(user)}), user["id"])


@router.post("/api/auth/login")
def login(payload: Credentials):
    user = database.authenticate(storage.DATA, payload.identifier, payload.password)
    if not user:
        raise HTTPException(401, "Username or password is incorrect.")
    return set_session(JSONResponse({"user": user_payload(user)}), user["id"])


@router.post("/api/auth/recover")
def recover(payload: RecoveryRequest, tasks: BackgroundTasks):
    if not mail.available():
        raise HTTPException(503, "Account recovery by email is not set up yet.")
    issued = database.issue_reset_code(storage.DATA, payload.email)
    if issued:
        user, code = issued
        tasks.add_task(
            mail.send_recovery, storage.DATA, user["email"], user["username"], code, database.CODE_MINUTES
        )
    return {"ok": True}


@router.post("/api/auth/reset")
def reset(payload: PasswordReset):
    try:
        user = database.reset_password(storage.DATA, payload.email, payload.code, payload.password)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not user:
        raise HTTPException(400, "That code is wrong or has expired. Request a new one.")
    return set_session(JSONResponse({"user": user_payload(user)}), user["id"])


@router.post("/api/auth/logout")
def logout(request: Request):
    database.delete_session(storage.DATA, request.cookies.get(SESSION_COOKIE))
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="lax")
    return response


@router.get("/api/auth/me")
def me(request: Request):
    user = current_user(request)
    return {"user": user_payload(user) if user else None}


def guest_subject(request: Request, day: int):
    address = request.client.host if request.client else "unknown"
    return database.token_hash(f"{day}:{address}")


def scan_allowance(request: Request, user, scan=None):
    day = int(time.time()) // 86400
    reset_at = (day + 1) * 86400
    limit = ACCOUNT_SCANS if user else GUEST_SCANS
    subject = f"user:{user['id']}" if user else f"guest:{guest_subject(request, day)}"
    used = database.scan_usage(storage.DATA, day, subject, limit, scan)
    if used is None:
        message = "Daily scan limit reached. Your scans reset at midnight UTC."
        if not user:
            message = "You’ve used your guest scans today. Create an account or log in for more scans."
        raise HTTPException(
            429,
            message,
            headers={
                "Retry-After": str(max(1, reset_at - int(time.time()))),
                "X-Scan-Limit": "account" if user else "guest",
            },
        )
    return {
        "limit": limit,
        "remaining": max(0, limit - used),
        "reset_at": reset_at,
        "signed_in": user is not None,
        "account_limit": ACCOUNT_SCANS,
    }


@router.get("/api/scan-usage")
def get_scan_usage(request: Request):
    return scan_allowance(request, current_user(request))


def code_challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def lichess_client_id():
    return os.environ.get("FAIRPLAY_LICHESS_CLIENT_ID")


def google_credentials():
    client_id, secret = (
        os.environ.get("FAIRPLAY_GOOGLE_CLIENT_ID"),
        os.environ.get("FAIRPLAY_GOOGLE_CLIENT_SECRET"),
    )
    return (client_id, secret) if client_id and secret else None


@router.get("/api/accounts/providers")
def account_providers():
    return {
        "lichess": {"available": bool(lichess_client_id())},
        "google": {"available": bool(google_credentials())},
    }


def safe_return(value: str):
    try:
        url = urlparse(value or "/")
    except ValueError:
        return "/"
    if url.scheme or url.netloc or url.path not in GOOGLE_RETURNS:
        return "/"
    return url.path + (f"?{url.query}" if url.query else "")


@router.get("/api/auth/google/start")
def google_start(next: str = "/"):
    credentials = google_credentials()
    if not credentials:
        raise HTTPException(503, "Google sign-in is unavailable.")
    base = site_url()
    redirect_uri = f"{base}/api/auth/google/callback"
    state, verifier = database.create_login_state(storage.DATA, redirect_uri, safe_return(next))
    challenge = code_challenge(verifier)
    query = urlencode(
        {
            "response_type": "code",
            "client_id": credentials[0],
            "redirect_uri": redirect_uri,
            "scope": "openid email profile",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    response = RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{query}", status_code=302)
    response.set_cookie(
        GOOGLE_STATE_COOKIE,
        database.token_hash(state),
        max_age=600,
        httponly=True,
        secure=base.startswith("https://"),
        samesite="lax",
        path="/api/auth/google",
    )
    return response


@router.get("/api/auth/google/callback")
def google_callback(
    request: Request, tasks: BackgroundTasks, state: str = "", code: str = "", error: str = ""
):
    base = site_url()

    def fail(reason: str):
        response = RedirectResponse(f"{base}/login?error={reason}", status_code=302)
        response.delete_cookie(GOOGLE_STATE_COOKIE, path="/api/auth/google")
        return response

    credentials = google_credentials()
    if error or not state or not code or not credentials:
        return fail("google_declined" if error else "google_failed")
    if request.cookies.get(GOOGLE_STATE_COOKIE) != database.token_hash(state):
        return fail("google_expired")
    pending = database.consume_login_state(storage.DATA, state)
    if not pending:
        return fail("google_expired")
    try:
        token_response = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "grant_type": "authorization_code",
                "client_id": credentials[0],
                "client_secret": credentials[1],
                "redirect_uri": pending["redirect_uri"],
                "code": code,
                "code_verifier": pending["verifier"],
            },
            timeout=15,
            follow_redirects=False,
        )
        token_response.raise_for_status()
        claims = google_claims(token_response.json().get("id_token"), credentials[0])
        new = not database.has_account(storage.DATA, claims["email"])
        user = database.user_for_google(storage.DATA, claims["sub"], claims["email"], claims.get("name", ""))
        if new and user["created_at"] > time.time() - 60:
            announce_signup(tasks, user, "Google")
    except (httpx.HTTPError, ValueError, sqlite3.IntegrityError):
        logger.exception("Google sign-in failed")
        return fail("google_failed")
    response = RedirectResponse(f"{base}{pending['next_path']}", status_code=302)
    response.delete_cookie(GOOGLE_STATE_COOKIE, path="/api/auth/google")
    return set_session(response, user["id"])


def google_claims(id_token, client_id):
    if not isinstance(id_token, str) or id_token.count(".") != 2:
        raise ValueError("Google did not return an identity.")
    payload = id_token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    if claims.get("aud") != client_id or claims.get("iss") not in {
        "https://accounts.google.com",
        "accounts.google.com",
    }:
        raise ValueError("The identity was not issued for this site.")
    if float(claims.get("exp", 0)) < time.time():
        raise ValueError("The identity has expired.")
    if not claims.get("sub") or not claims.get("email") or claims.get("email_verified") is not True:
        raise ValueError("Google did not verify an email address.")
    return claims


@router.get("/api/accounts/lichess/start")
def oauth_start(request: Request):
    user = require_user(request)
    client_id = lichess_client_id()
    if not client_id:
        raise HTTPException(503, "Lichess connection is unavailable.")
    base = site_url()
    redirect_uri = f"{base}/api/accounts/lichess/callback"
    state, verifier = database.create_oauth_state(storage.DATA, user["id"], "lichess", redirect_uri)
    challenge = code_challenge(verifier)
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return RedirectResponse(f"https://lichess.org/oauth?{query}", status_code=302)


@router.get("/api/accounts/lichess/callback")
def oauth_callback(state: str = "", code: str = "", error: str = ""):
    base = site_url()
    if error or not state or not code:
        return RedirectResponse(f"{base}/account?error=permission_declined", status_code=302)
    pending = database.consume_oauth_state(storage.DATA, state, "lichess")
    if not pending:
        return RedirectResponse(f"{base}/account?error=expired_link", status_code=302)
    client_id = lichess_client_id()
    if not client_id:
        return RedirectResponse(f"{base}/account?error=link_failed", status_code=302)
    try:
        token_response = httpx.post(
            "https://lichess.org/api/token",
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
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
        profile_response = httpx.get(
            "https://lichess.org/api/account", headers=headers, timeout=15, follow_redirects=False
        )
        profile_response.raise_for_status()
        profile = profile_response.json()
        username = profile.get("username") or profile.get("preferred_username") or profile.get("name")
        provider_id = profile.get("id") or profile.get("sub") or username
        if not username or not provider_id:
            raise ValueError("Provider profile did not identify an account.")
        database.link_account(
            storage.DATA,
            pending["user_id"],
            "lichess",
            str(provider_id),
            str(username),
            profile.get("avatar") or profile.get("picture"),
        )
    except (httpx.HTTPError, ValueError, sqlite3.IntegrityError):
        logger.exception("Lichess OAuth callback failed")
        return RedirectResponse(f"{base}/account?error=link_failed", status_code=302)
    return RedirectResponse(f"{base}/account?linked=lichess", status_code=302)


@router.delete("/api/accounts/lichess")
def remove_linked_account(request: Request):
    user = require_user(request)
    database.unlink_account(storage.DATA, user["id"], "lichess")
    return {"ok": True}


@router.get("/api/me/reports")
def saved_reports(request: Request):
    user = require_user(request)
    return {"reports": database.reports(storage.DATA, user["id"])}


@router.get("/api/me/reports/{report_id}")
def get_saved_report(report_id: str, request: Request):
    user = require_user(request)
    if not REPORT_ID.fullmatch(report_id):
        raise HTTPException(404, "Unknown report")
    report = database.saved_report(storage.DATA, user["id"], report_id)
    if not report:
        raise HTTPException(404, "Unknown saved report")
    return {"report": report}


@router.post("/api/me/reports/{report_id}")
def save_report(report_id: str, request: Request):
    user = require_user(request)
    if not REPORT_ID.fullmatch(report_id):
        raise HTTPException(404, "Unknown report")
    result = storage.read_json(storage.DATA / "jobs" / f"{report_id}.json") or {}
    report = result.get("report") if result.get("status") == "ready" else None
    if not report:
        raise HTTPException(404, "Unknown report")
    database.save_report(storage.DATA, user["id"], report_id, report)
    return {"ok": True}


@router.delete("/api/me/reports")
def delete_saved_reports(request: Request):
    user = require_user(request)
    database.clear_reports(storage.DATA, user["id"])
    return {"ok": True}

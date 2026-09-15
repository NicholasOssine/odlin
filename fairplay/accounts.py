from __future__ import annotations

import logging
import os
import time

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import database, mail, storage

logger = logging.getLogger(__name__)
router = APIRouter()
SESSION_COOKIE = "odlin_session"
GUEST_SCANS, ACCOUNT_SCANS = 3, 25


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

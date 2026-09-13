from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

SESSION_DAYS = 30
USERNAME = re.compile(r"^[A-Za-z0-9_]{3,20}$")
CODE_MINUTES = 15
CODE_ATTEMPTS = 5
CODE_WAIT_SECONDS = 60
CODES_PER_DAY = 5
EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def database_path(data_dir: Path) -> Path:
    configured = os.environ.get("FAIRPLAY_DATABASE_PATH")
    return Path(configured).expanduser().resolve() if configured else data_dir / "odlin.sqlite3"


@contextmanager
def connection(data_dir: Path):
    path = database_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        yield db
        db.commit()
    finally:
        db.close()


def initialize(data_dir: Path):
    with connection(data_dir) as db:
        db.executescript(
            """
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
            CREATE TABLE IF NOT EXISTS linked_accounts (
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                provider TEXT NOT NULL CHECK(provider = 'lichess'),
                provider_user_id TEXT NOT NULL,
                username TEXT NOT NULL,
                avatar TEXT,
                linked_at REAL NOT NULL,
                PRIMARY KEY(user_id, provider),
                UNIQUE(provider, provider_user_id)
            );
            CREATE TABLE IF NOT EXISTS saved_reports (
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                report_id TEXT NOT NULL,
                username TEXT NOT NULL,
                platform TEXT NOT NULL,
                report_json TEXT NOT NULL,
                saved_at REAL NOT NULL,
                PRIMARY KEY(user_id, report_id)
            );
            CREATE INDEX IF NOT EXISTS saved_reports_recent ON saved_reports(user_id, saved_at DESC);
            CREATE TABLE IF NOT EXISTS scan_usage (
                day INTEGER NOT NULL,
                subject TEXT NOT NULL,
                scan TEXT NOT NULL,
                PRIMARY KEY(day, subject, scan)
            );
            CREATE TABLE IF NOT EXISTS google_identities (
                google_sub TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                linked_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS google_identities_user ON google_identities(user_id);
            CREATE TABLE IF NOT EXISTS login_states (
                state_hash TEXT PRIMARY KEY,
                verifier TEXT NOT NULL,
                redirect_uri TEXT NOT NULL,
                next_path TEXT NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reset_codes (
                user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                code_hash TEXT,
                expires_at REAL NOT NULL,
                attempts INTEGER NOT NULL,
                sent_at REAL NOT NULL,
                day INTEGER NOT NULL,
                sent_today INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS oauth_states (
                state_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                provider TEXT NOT NULL,
                verifier TEXT NOT NULL,
                redirect_uri TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            );
            """
        )


def free_username(db, *wanted: str) -> str:
    cleaned = [re.sub(r"[^A-Za-z0-9_]", "", value)[:20] for value in wanted]
    base = next((value for value in cleaned if len(value) >= 3), "player")
    candidate, number = base, 1
    while db.execute("SELECT 1 FROM users WHERE username=?", (candidate,)).fetchone():
        number += 1
        candidate = base[: 20 - len(str(number))] + str(number)
    return candidate


def scan_usage(data_dir: Path, day: int, subject: str, limit: int, scan: str | None = None):
    with connection(data_dir) as db:
        if scan is not None:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM scan_usage WHERE day < ?", (day,))
        used = db.execute(
            "SELECT COUNT(*) FROM scan_usage WHERE day=? AND subject=?", (day, subject)
        ).fetchone()[0]
        if scan is None:
            return used
        existing = db.execute(
            "SELECT 1 FROM scan_usage WHERE day=? AND subject=? AND scan=?",
            (day, subject, scan),
        ).fetchone()
        if existing:
            return used
        if used >= limit:
            return None
        db.execute("INSERT INTO scan_usage(day,subject,scan) VALUES(?,?,?)", (day, subject, scan))
        return used + 1


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not EMAIL.fullmatch(email):
        raise ValueError("Enter a valid email address.")
    return email


def password_hash(password: str) -> str:
    if not 8 <= len(password) <= 256:
        raise ValueError("Use between 8 and 256 characters for your password.")
    salt = secrets.token_bytes(16)
    value = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)
    return (
        "scrypt$32768$8$1$"
        + base64.urlsafe_b64encode(salt).decode()
        + "$"
        + base64.urlsafe_b64encode(value).decode()
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        kind, n, r, p, salt, expected = encoded.split("$")
        if kind != "scrypt":
            return False
        value = hashlib.scrypt(
            password.encode(),
            salt=base64.urlsafe_b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=32,
            maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(value, base64.urlsafe_b64decode(expected))
    except (ValueError, TypeError):
        return False


def public_user(row, accounts=None):
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "display_name": row["display_name"],
        "created_at": row["created_at"],
        "accounts": list(accounts or []),
    }


def create_user(data_dir: Path, email: str, password: str, username: str):
    email = normalize_email(email)
    username = username.strip()
    if not USERNAME.fullmatch(username):
        raise ValueError("Use 3 to 20 letters, numbers or underscores for your username.")
    encoded = password_hash(password)
    identity = uuid.uuid4().hex
    try:
        with connection(data_dir) as db:
            db.execute(
                "INSERT INTO users(id,email,username,display_name,password_hash,created_at) VALUES(?,?,?,?,?,?)",
                (identity, email, username, username, encoded, time.time()),
            )
            return db.execute("SELECT * FROM users WHERE id=?", (identity,)).fetchone()
    except sqlite3.IntegrityError as exc:
        taken = "username" if "username" in str(exc) else "email"
        raise ValueError(f"An account with that {taken} already exists.") from exc


def authenticate(data_dir: Path, identifier: str, password: str):
    identifier = identifier.strip()
    column = "email" if "@" in identifier else "username"
    with connection(data_dir) as db:
        row = db.execute(f"SELECT * FROM users WHERE {column}=?", (identifier,)).fetchone()
    return row if row and verify_password(password, row["password_hash"]) else None


def has_account(data_dir: Path, email: str) -> bool:
    with connection(data_dir) as db:
        return db.execute("SELECT 1 FROM users WHERE email=?", (email.strip(),)).fetchone() is not None


def account_count(data_dir: Path) -> int:
    with connection(data_dir) as db:
        return db.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def issue_reset_code(data_dir: Path, email: str):
    try:
        email = normalize_email(email)
    except ValueError:
        return None
    now = time.time()
    day = int(now) // 86400
    with connection(data_dir) as db:
        db.execute("BEGIN IMMEDIATE")
        user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if not user:
            return None
        last = db.execute("SELECT * FROM reset_codes WHERE user_id=?", (user["id"],)).fetchone()
        sent_today = last["sent_today"] if last and last["day"] == day else 0
        if sent_today >= CODES_PER_DAY or (last and now - last["sent_at"] < CODE_WAIT_SECONDS):
            return None
        code = f"{secrets.randbelow(10**6):06d}"
        db.execute(
            "INSERT OR REPLACE INTO reset_codes VALUES(?,?,?,?,?,?,?)",
            (
                user["id"],
                token_hash(f"{user['id']}:{code}"),
                now + CODE_MINUTES * 60,
                0,
                now,
                day,
                sent_today + 1,
            ),
        )
    return user, code


def reset_password(data_dir: Path, email: str, code: str, password: str):
    encoded = password_hash(password)
    try:
        email = normalize_email(email)
    except ValueError:
        return None
    with connection(data_dir) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT reset_codes.* FROM reset_codes JOIN users ON users.id=reset_codes.user_id WHERE users.email=?",
            (email,),
        ).fetchone()
        if (
            not row
            or not row["code_hash"]
            or row["expires_at"] < time.time()
            or row["attempts"] >= CODE_ATTEMPTS
        ):
            return None
        if not hmac.compare_digest(row["code_hash"], token_hash(f"{row['user_id']}:{code.strip()}")):
            db.execute("UPDATE reset_codes SET attempts=attempts+1 WHERE user_id=?", (row["user_id"],))
            return None
        db.execute("UPDATE reset_codes SET code_hash=NULL WHERE user_id=?", (row["user_id"],))
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (encoded, row["user_id"]))
        db.execute("DELETE FROM sessions WHERE user_id=?", (row["user_id"],))
        return db.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(data_dir: Path, user_id: str):
    token = secrets.token_urlsafe(40)
    now = time.time()
    with connection(data_dir) as db:
        db.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        db.execute(
            "INSERT INTO sessions(token_hash,user_id,created_at,expires_at) VALUES(?,?,?,?)",
            (token_hash(token), user_id, now, now + SESSION_DAYS * 86400),
        )
    return token


def delete_session(data_dir: Path, token: str | None):
    if token:
        with connection(data_dir) as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(token),))


def session_user(data_dir: Path, token: str | None):
    if not token:
        return None
    with connection(data_dir) as db:
        return db.execute(
            "SELECT users.* FROM sessions JOIN users ON users.id=sessions.user_id WHERE sessions.token_hash=? AND sessions.expires_at>?",
            (token_hash(token), time.time()),
        ).fetchone()


def linked_accounts(data_dir: Path, user_id: str):
    with connection(data_dir) as db:
        return [
            dict(row)
            for row in db.execute(
                "SELECT provider,provider_user_id,username,avatar,linked_at FROM linked_accounts WHERE user_id=? ORDER BY linked_at DESC",
                (user_id,),
            )
        ]


def link_account(
    data_dir: Path,
    user_id: str,
    provider: str,
    provider_user_id: str,
    username: str,
    avatar: str | None = None,
):
    with connection(data_dir) as db:
        owner = db.execute(
            "SELECT user_id FROM linked_accounts WHERE provider=? AND provider_user_id=?",
            (provider, provider_user_id),
        ).fetchone()
        if owner and owner["user_id"] != user_id:
            raise ValueError("That chess account is already linked to another Odlin account.")
        db.execute(
            """INSERT INTO linked_accounts(user_id,provider,provider_user_id,username,avatar,linked_at)
               VALUES(?,?,?,?,?,?) ON CONFLICT(user_id,provider) DO UPDATE SET
               provider_user_id=excluded.provider_user_id,username=excluded.username,avatar=excluded.avatar,linked_at=excluded.linked_at""",
            (user_id, provider, str(provider_user_id), username, avatar, time.time()),
        )


def unlink_account(data_dir: Path, user_id: str, provider: str):
    with connection(data_dir) as db:
        db.execute("DELETE FROM linked_accounts WHERE user_id=? AND provider=?", (user_id, provider))


def save_report(data_dir: Path, user_id: str, report_id: str, report: dict):
    with connection(data_dir) as db:
        db.execute(
            """INSERT INTO saved_reports(user_id,report_id,username,platform,report_json,saved_at) VALUES(?,?,?,?,?,?)
               ON CONFLICT(user_id,report_id) DO UPDATE SET username=excluded.username,platform=excluded.platform,report_json=excluded.report_json,saved_at=excluded.saved_at""",
            (
                user_id,
                report_id,
                report["username"],
                report["platform"],
                json.dumps(report, separators=(",", ":")),
                time.time(),
            ),
        )


def reports(data_dir: Path, user_id: str, limit=8):
    with connection(data_dir) as db:
        return [
            dict(row)
            for row in db.execute(
                "SELECT report_id AS id,username,platform,saved_at FROM saved_reports WHERE user_id=? ORDER BY saved_at DESC LIMIT ?",
                (user_id, limit),
            )
        ]


def saved_report(data_dir: Path, user_id: str, report_id: str):
    with connection(data_dir) as db:
        row = db.execute(
            "SELECT report_json FROM saved_reports WHERE user_id=? AND report_id=?",
            (user_id, report_id),
        ).fetchone()
    return json.loads(row["report_json"]) if row else None


def clear_reports(data_dir: Path, user_id: str):
    with connection(data_dir) as db:
        db.execute("DELETE FROM saved_reports WHERE user_id=?", (user_id,))


def create_oauth_state(data_dir: Path, user_id: str, provider: str, redirect_uri: str):
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    now = time.time()
    with connection(data_dir) as db:
        db.execute("DELETE FROM oauth_states WHERE expires_at < ?", (now,))
        db.execute(
            "INSERT INTO oauth_states(state_hash,user_id,provider,verifier,redirect_uri,created_at,expires_at) VALUES(?,?,?,?,?,?,?)",
            (token_hash(state), user_id, provider, verifier, redirect_uri, now, now + 600),
        )
    return state, verifier


def consume_oauth_state(data_dir: Path, state: str, provider: str):
    with connection(data_dir) as db:
        row = db.execute(
            "SELECT * FROM oauth_states WHERE state_hash=? AND provider=? AND expires_at>?",
            (token_hash(state), provider, time.time()),
        ).fetchone()
        if row:
            db.execute("DELETE FROM oauth_states WHERE state_hash=?", (token_hash(state),))
        return row


def create_login_state(data_dir: Path, redirect_uri: str, next_path: str):
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    now = time.time()
    with connection(data_dir) as db:
        db.execute("DELETE FROM login_states WHERE expires_at < ?", (now,))
        db.execute(
            "INSERT INTO login_states(state_hash,verifier,redirect_uri,next_path,expires_at) VALUES(?,?,?,?,?)",
            (token_hash(state), verifier, redirect_uri, next_path, now + 600),
        )
    return state, verifier


def consume_login_state(data_dir: Path, state: str):
    with connection(data_dir) as db:
        row = db.execute(
            "SELECT * FROM login_states WHERE state_hash=? AND expires_at>?", (token_hash(state), time.time())
        ).fetchone()
        if row:
            db.execute("DELETE FROM login_states WHERE state_hash=?", (token_hash(state),))
        return row


def user_for_google(data_dir: Path, sub: str, email: str, name: str):
    email = normalize_email(email)
    now = time.time()
    with connection(data_dir) as db:
        row = db.execute(
            "SELECT users.* FROM google_identities JOIN users ON users.id=google_identities.user_id WHERE google_sub=?",
            (sub,),
        ).fetchone()
        if row:
            return row
        row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if not row:
            identity = uuid.uuid4().hex
            display = (name or email.split("@")[0]).strip()[:50]
            if len(display) < 2:
                display = email.split("@")[0][:50].ljust(2, "_")
            db.execute(
                "INSERT INTO users(id,email,username,display_name,password_hash,created_at) VALUES(?,?,?,?,?,?)",
                (identity, email, free_username(db, display, email.split("@")[0]), display, "google", now),
            )
            row = db.execute("SELECT * FROM users WHERE id=?", (identity,)).fetchone()
        db.execute(
            "INSERT INTO google_identities(google_sub,user_id,linked_at) VALUES(?,?,?)", (sub, row["id"], now)
        )
        return row

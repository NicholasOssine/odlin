from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def database_path(data_dir: Path) -> Path:
    configured = os.environ.get("FAIRPLAY_DATABASE_PATH")
    return Path(configured).expanduser().resolve() if configured else data_dir / "fairplay.sqlite3"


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
                provider TEXT NOT NULL CHECK(provider IN ('chess.com', 'lichess')),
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
                report_json TEXT,
                saved_at REAL NOT NULL,
                PRIMARY KEY(user_id, report_id)
            );
            CREATE INDEX IF NOT EXISTS saved_reports_recent ON saved_reports(user_id, saved_at DESC);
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
        columns = {row["name"] for row in db.execute("PRAGMA table_info(saved_reports)")}
        if "report_json" not in columns:
            db.execute("ALTER TABLE saved_reports ADD COLUMN report_json TEXT")

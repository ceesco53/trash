#!/usr/bin/env python3
"""SQLite-backed subscriber store."""
from __future__ import annotations

import os
import secrets
import sqlite3
from typing import List, Optional

DB_PATH = os.getenv("SUBSCRIBERS_DB", "subscribers.db")


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    with _conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS subscribers (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                email      TEXT,
                phone      TEXT,
                token      TEXT UNIQUE NOT NULL,
                created_at TEXT DEFAULT (datetime('now'))
            )
        """)


def add_subscriber(email: Optional[str], phone: Optional[str]) -> str:
    token = secrets.token_urlsafe(24)
    with _conn() as conn:
        conn.execute(
            "INSERT INTO subscribers (email, phone, token) VALUES (?, ?, ?)",
            (email or None, phone or None, token),
        )
    return token


def remove_subscriber(token: str) -> bool:
    with _conn() as conn:
        cur = conn.execute("DELETE FROM subscribers WHERE token = ?", (token,))
        return cur.rowcount > 0


def get_all() -> List[sqlite3.Row]:
    with _conn() as conn:
        return conn.execute("SELECT * FROM subscribers").fetchall()

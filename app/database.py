"""SQLite connection management, UTC helpers, and JSON utilities."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app import config


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


@contextmanager
def connect(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_setting(key: str, default: Any = None, db_path: Path | None = None) -> Any:
    with connect(db_path) as conn:
        row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row["value_json"])
    except Exception:
        return default


def set_setting(key: str, value: Any, db_path: Path | None = None) -> None:
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (key, json.dumps(value, ensure_ascii=False), utc_now()),
        )


def add_quota_usage(service: str, units: int, db_path: Path | None = None) -> int:
    day = today_utc()
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO quota_usage (day, service, units)
            VALUES (?, ?, ?)
            ON CONFLICT(day, service) DO UPDATE SET units = units + excluded.units
            """,
            (day, service, units),
        )
        row = conn.execute(
            "SELECT units FROM quota_usage WHERE day = ? AND service = ?", (day, service)
        ).fetchone()
    return int(row["units"]) if row else units


def get_quota_usage(service: str, db_path: Path | None = None) -> int:
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT units FROM quota_usage WHERE day = ? AND service = ?",
            (today_utc(), service),
        ).fetchone()
    return int(row["units"]) if row else 0

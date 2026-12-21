"""Audit logging and database backup/restore utilities."""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app import config
from app.database import connect, utc_now


def log_audit(
    action: str,
    target: str = "",
    detail: dict[str, Any] | None = None,
    severity: str = "info",
    actor: str = "owner",
    db_path: Path | None = None,
) -> None:
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (actor, action, target, severity, detail_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (actor, action, target, severity, json.dumps(detail or {}, ensure_ascii=False), utc_now()),
        )


def list_audit_logs(limit: int = 80, db_path: Path | None = None) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
            (max(1, min(300, limit)),),
        ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item["detail"] = json.loads(item.pop("detail_json") or "{}")
        except Exception:
            item["detail"] = {}
        out.append(item)
    return out


def create_backup(db_path: Path | None = None) -> dict[str, Any]:
    src = db_path or config.DB_PATH
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = config.BACKUP_DIR / f"growth_os_backup_{stamp}.db"
    shutil.copy2(src, dest)
    log_audit("database_backup", target=dest.name, detail={"size_bytes": dest.stat().st_size})
    return {"ok": True, "filename": dest.name, "size_bytes": dest.stat().st_size, "created_at": utc_now()}

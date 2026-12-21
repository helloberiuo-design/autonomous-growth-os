"""Integration Marketplace: provider CRUD, preferred/fallback ordering, live tests, usage/error tracking."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from app.audit import log_audit
from app.database import connect, utc_now
from app.security import decrypt_text, encrypt_text
from app.services import mcp_client

VALID_CATEGORIES = {"ai_model", "video_gen", "image_gen", "voice", "mcp", "automation"}


def _serialize_provider(row: Any) -> dict[str, Any]:
    item = dict(row)
    item["has_api_key"] = bool(item.pop("encrypted_api_key", ""))
    item["enabled"] = bool(item["enabled"])
    item["is_preferred"] = bool(item["is_preferred"])
    try:
        item["meta"] = json.loads(item.pop("meta_json") or "{}")
    except Exception:
        item["meta"] = {}
    return item


def list_providers(category: str | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        if category:
            rows = conn.execute(
                "SELECT * FROM providers WHERE category = ? ORDER BY is_preferred DESC, priority ASC, id DESC",
                (category.strip().lower(),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM providers ORDER BY category ASC, is_preferred DESC, priority ASC, id DESC"
            ).fetchall()
    return [_serialize_provider(r) for r in rows]


def add_provider(
    *,
    name: str,
    category: str,
    provider_type: str,
    endpoint_url: str = "",
    model_name: str = "",
    auth_header_name: str = "Authorization",
    api_key: str = "",
    is_preferred: bool = False,
    priority: int = 10,
    meta: dict[str, Any] | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    cat = category.strip().lower()
    if cat not in VALID_CATEGORIES:
        raise ValueError(f"Invalid category. Choose from: {', '.join(sorted(VALID_CATEGORIES))}")
    now = utc_now()
    enc = encrypt_text(api_key.strip()) if api_key.strip() else ""
    with connect(db_path) as conn:
        if is_preferred:
            conn.execute("UPDATE providers SET is_preferred = 0 WHERE category = ?", (cat,))
        cur = conn.execute(
            """
            INSERT INTO providers
                (name, category, provider_type, endpoint_url, model_name, auth_header_name,
                 encrypted_api_key, enabled, is_preferred, priority, meta_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
            """,
            (
                name.strip(),
                cat,
                provider_type.strip().lower(),
                endpoint_url.strip(),
                model_name.strip(),
                auth_header_name.strip() or "Authorization",
                enc,
                1 if is_preferred else 0,
                int(priority),
                json.dumps(meta or {}, ensure_ascii=False),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM providers WHERE id = ?", (int(cur.lastrowid),)).fetchone()
    log_audit("provider_added", target=name.strip(), detail={"category": cat, "type": provider_type})
    return _serialize_provider(row)


def update_provider(
    provider_id: int,
    *,
    enabled: bool | None = None,
    is_preferred: bool | None = None,
    priority: int | None = None,
    api_key: str | None = None,
    endpoint_url: str | None = None,
    model_name: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM providers WHERE id = ?", (provider_id,)).fetchone()
        if not row:
            raise LookupError("Provider not found")
        if is_preferred:
            conn.execute("UPDATE providers SET is_preferred = 0 WHERE category = ?", (row["category"],))
        updates = ["updated_at = ?"]
        vals: list[Any] = [utc_now()]
        if enabled is not None:
            updates.append("enabled = ?")
            vals.append(1 if enabled else 0)
        if is_preferred is not None:
            updates.append("is_preferred = ?")
            vals.append(1 if is_preferred else 0)
        if priority is not None:
            updates.append("priority = ?")
            vals.append(int(priority))
        if api_key is not None and api_key.strip():
            updates.append("encrypted_api_key = ?")
            vals.append(encrypt_text(api_key.strip()))
        if endpoint_url is not None:
            updates.append("endpoint_url = ?")
            vals.append(endpoint_url.strip())
        if model_name is not None:
            updates.append("model_name = ?")
            vals.append(model_name.strip())
        vals.append(provider_id)
        conn.execute(f"UPDATE providers SET {', '.join(updates)} WHERE id = ?", vals)
        updated = conn.execute("SELECT * FROM providers WHERE id = ?", (provider_id,)).fetchone()
    log_audit("provider_updated", target=row["name"], detail={"enabled": enabled, "is_preferred": is_preferred})
    return _serialize_provider(updated)


def delete_provider(provider_id: int, db_path: Path | None = None) -> None:
    with connect(db_path) as conn:
        row = conn.execute("SELECT name, provider_type FROM providers WHERE id = ?", (provider_id,)).fetchone()
        if not row:
            raise LookupError("Provider not found")
        if row["provider_type"] == "local_ffmpeg":
            raise ValueError("Built-in local FFmpeg provider cannot be deleted (disable it instead).")
        conn.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
    log_audit("provider_deleted", target=row["name"])


def record_provider_outcome(provider_id: int, ok: bool, error: str = "", db_path: Path | None = None) -> None:
    with connect(db_path) as conn:
        if ok:
            conn.execute(
                "UPDATE providers SET usage_count = usage_count + 1, last_status = 'ok', last_error = '', updated_at = ? WHERE id = ?",
                (utc_now(), provider_id),
            )
        else:
            conn.execute(
                "UPDATE providers SET error_count = error_count + 1, last_status = 'error', last_error = ?, updated_at = ? WHERE id = ?",
                (error[:240], utc_now(), provider_id),
            )


def test_provider(provider_id: int, db_path: Path | None = None) -> dict[str, Any]:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM providers WHERE id = ?", (provider_id,)).fetchone()
    if not row:
        raise LookupError("Provider not found")
    ptype = row["provider_type"]
    api_key = decrypt_text(row["encrypted_api_key"])
    url = row["endpoint_url"]

    if ptype == "local_ffmpeg":
        import shutil
        ok = bool(shutil.which("ffmpeg"))
        msg = "FFmpeg installed and ready for local rendering" if ok else "FFmpeg missing"
        record_provider_outcome(provider_id, ok, "" if ok else msg, db_path)
        return {"ok": ok, "message": msg, "tools": []}

    if ptype == "mcp_http" or row["category"] == "mcp":
        res = mcp_client.test_and_list_tools(url, row["auth_header_name"], api_key)
        record_provider_outcome(provider_id, res["ok"], res["error"], db_path)
        return {"ok": res["ok"], "message": f"Connected ({len(res['tools'])} tools)" if res["ok"] else res["error"], "tools": res["tools"]}

    if ptype == "gemini":
        if not api_key:
            record_provider_outcome(provider_id, False, "Missing API key", db_path)
            return {"ok": False, "message": "Missing Gemini API key", "tools": []}
        try:
            with httpx.Client(timeout=12.0) as client:
                r = client.get("https://generativelanguage.googleapis.com/v1beta/models", params={"key": api_key})
            ok = r.status_code == 200
            msg = "Gemini API verified live" if ok else f"HTTP {r.status_code}"
            record_provider_outcome(provider_id, ok, "" if ok else msg, db_path)
            return {"ok": ok, "message": msg, "tools": []}
        except Exception as exc:
            record_provider_outcome(provider_id, False, str(exc), db_path)
            return {"ok": False, "message": str(exc), "tools": []}

    if not url:
        return {"ok": False, "message": "Endpoint URL not configured", "tools": []}
    try:
        headers = {}
        if api_key:
            headers[row["auth_header_name"] or "Authorization"] = f"Bearer {api_key}"
        with httpx.Client(timeout=10.0) as client:
            r = client.head(url, headers=headers)
        ok = r.status_code < 500
        msg = f"Endpoint reachable (HTTP {r.status_code})" if ok else f"Server error HTTP {r.status_code}"
        record_provider_outcome(provider_id, ok, "" if ok else msg, db_path)
        return {"ok": ok, "message": msg, "tools": []}
    except Exception as exc:
        record_provider_outcome(provider_id, False, str(exc), db_path)
        return {"ok": False, "message": str(exc), "tools": []}


def get_preferred_provider(category: str, db_path: Path | None = None) -> dict[str, Any] | None:
    items = [p for p in list_providers(category, db_path) if p["enabled"]]
    return items[0] if items else None

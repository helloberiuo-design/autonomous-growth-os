"""Automated 3-Platform Publishing System (YouTube, Instagram, Facebook) with idempotency, retries & approval gate."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from app import config
from app.audit import log_audit
from app.database import add_quota_usage, connect, get_quota_usage, utc_now
from app.security import content_fingerprint, get_secret

PLATFORMS = {"youtube", "instagram", "facebook"}


def list_accounts(db_path: Path | None = None) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM platform_accounts ORDER BY platform ASC").fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["connected"] = bool(item["connected"])
        item["capabilities"] = json.loads(item.pop("capabilities_json") or "{}")
        p = item["platform"]
        if p == "youtube":
            item["has_token"] = bool(get_secret("youtube_oauth_access_token", db_path))
            item["has_api_key"] = bool(get_secret("youtube_api_key", db_path))
        elif p == "instagram":
            item["has_token"] = bool(get_secret("instagram_access_token", db_path))
            item["has_api_key"] = bool(get_secret("instagram_user_id", db_path))
        elif p == "facebook":
            item["has_token"] = bool(get_secret("facebook_page_access_token", db_path))
            item["has_api_key"] = bool(get_secret("facebook_page_id", db_path))
        out.append(item)
    return out


def connect_account(platform: str, account_name: str, account_id: str, handle: str = "", db_path: Path | None = None) -> dict[str, Any]:
    plat = platform.strip().lower()
    if plat not in PLATFORMS:
        raise ValueError("Platform must be youtube, instagram, or facebook")
    with connect(db_path) as conn:
        conn.execute("UPDATE platform_accounts SET account_name = ?, account_id = ?, handle = ?, connected = 1, auth_status = 'configured', last_synced = ? WHERE platform = ?", (account_name.strip(), account_id.strip(), handle.strip(), utc_now(), plat))
    log_audit("platform_connected", target=plat, detail={"account_name": account_name})
    return next(a for a in list_accounts(db_path) if a["platform"] == plat)


def disconnect_account(platform: str, db_path: Path | None = None) -> dict[str, Any]:
    plat = platform.strip().lower()
    if plat not in PLATFORMS:
        raise ValueError("Platform must be youtube, instagram, or facebook")
    with connect(db_path) as conn:
        conn.execute("UPDATE platform_accounts SET connected = 0, auth_status = 'disconnected' WHERE platform = ?", (plat,))
    log_audit("platform_disconnected", target=plat)
    return next(a for a in list_accounts(db_path) if a["platform"] == plat)


def enqueue(*, content_item_id: int | None, platforms: list[str], title: str, caption: str = "", tags: list[str] | None = None, scheduled_at: str = "", dry_run: bool = True, db_path: Path | None = None) -> dict[str, Any]:
    valid = [p.strip().lower() for p in platforms if p.strip().lower() in PLATFORMS]
    if not valid:
        raise ValueError("Select at least one platform: youtube, instagram, or facebook")
    created, skipped_dupes = [], []
    now, tags_json = utc_now(), json.dumps(tags or [], ensure_ascii=False)
    with connect(db_path) as conn:
        for plat in valid:
            idem_key = content_fingerprint(plat, str(content_item_id or ""), title, scheduled_at)
            if conn.execute("SELECT id FROM publish_queue WHERE idempotency_key = ?", (idem_key,)).fetchone():
                skipped_dupes.append(plat); continue
            cur = conn.execute(
                "INSERT INTO publish_queue (content_item_id, platform, title, caption, tags_json, scheduled_at, idempotency_key, dry_run, owner_approved, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 'pending_approval', ?, ?)",
                (content_item_id, plat, title.strip(), caption.strip(), tags_json, scheduled_at.strip(), idem_key, 1 if dry_run else 0, now, now),
            )
            created.append({"id": int(cur.lastrowid), "platform": plat, "title": title.strip(), "dry_run": dry_run, "status": "pending_approval"})
    log_audit("publish_enqueued", target=title.strip(), detail={"created": len(created), "duplicates_skipped": skipped_dupes})
    return {"created": created, "duplicates_skipped": skipped_dupes}


def list_queue(limit: int = 60, db_path: Path | None = None) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM publish_queue ORDER BY id DESC LIMIT ?", (max(1, min(200, limit)),)).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["tags"] = json.loads(item.pop("tags_json") or "[]")
        item["response"] = json.loads(item.pop("response_json") or "{}")
        item["dry_run"] = bool(item["dry_run"])
        item["owner_approved"] = bool(item["owner_approved"])
        out.append(item)
    return out


def approve_item(item_id: int, approved: bool = True, db_path: Path | None = None) -> dict[str, Any]:
    with connect(db_path) as conn:
        row = conn.execute("SELECT title, platform FROM publish_queue WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise LookupError("Queue item not found")
        conn.execute("UPDATE publish_queue SET owner_approved = ?, status = ?, updated_at = ? WHERE id = ?", (1 if approved else 0, "approved" if approved else "pending_approval", utc_now(), item_id))
        updated = conn.execute("SELECT * FROM publish_queue WHERE id = ?", (item_id,)).fetchone()
    log_audit("publish_approval", target=f"{row['platform']}:{row['title']}", detail={"approved": approved})
    return dict(updated)


def _youtube_live_upload(item: dict[str, Any], video_path: str, db_path: Path | None) -> dict[str, Any]:
    token = get_secret("youtube_oauth_access_token", db_path)
    if not token:
        return {"ok": False, "error": "YouTube OAuth access token not configured (youtube.upload scope required)."}
    used = get_quota_usage("youtube_units", db_path)
    if used + 1600 > config.YOUTUBE_DAILY_QUOTA_LIMIT:
        return {"ok": False, "error": f"Quota guard blocked upload ({used}/{config.YOUTUBE_DAILY_QUOTA_LIMIT})."}
    if not video_path or not Path(video_path).exists():
        return {"ok": False, "error": "Rendered video file missing on disk."}
    metadata = {"snippet": {"title": item["title"][:100], "description": item["caption"], "tags": json.loads(item["tags_json"] or "[]"), "categoryId": "22"}, "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
    if item["scheduled_at"]:
        metadata["status"]["publishAt"] = item["scheduled_at"]
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with httpx.Client(timeout=60.0) as client:
            init_r = client.post("https://www.googleapis.com/upload/youtube/v3/videos", params={"uploadType": "resumable", "part": "snippet,status"}, headers={**headers, "Content-Type": "application/json"}, json=metadata)
            add_quota_usage("youtube_units", 1600, db_path)
            if init_r.status_code not in {200, 201}:
                return {"ok": False, "error": f"YouTube upload init failed (HTTP {init_r.status_code})"}
            loc = init_r.headers.get("Location", "")
            if not loc:
                return {"ok": False, "error": "Missing YouTube resumable Location URL"}
            put_r = client.put(loc, content=Path(video_path).read_bytes(), headers={**headers, "Content-Type": "video/mp4"})
            if put_r.status_code not in {200, 201}:
                return {"ok": False, "error": f"YouTube upload put failed (HTTP {put_r.status_code})"}
            body = put_r.json()
            return {"ok": True, "external_id": body.get("id", ""), "detail": body}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _meta_live_check(platform: str, db_path: Path | None) -> dict[str, Any]:
    if platform == "instagram":
        if not get_secret("instagram_access_token", db_path) or not get_secret("instagram_user_id", db_path):
            return {"ok": False, "error": "Instagram access token or Instagram User ID missing."}
        return {"ok": False, "error": "Instagram Graph API requires a publicly reachable HTTPS video_url for Reel containers."}
    if not get_secret("facebook_page_access_token", db_path) or not get_secret("facebook_page_id", db_path):
        return {"ok": False, "error": "Facebook Page access token or Page ID missing."}
    return {"ok": False, "error": "Facebook Page live video upload requires a verified Page token with pages_manage_posts permission."}


def execute_item(item_id: int, db_path: Path | None = None) -> dict[str, Any]:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM publish_queue WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise LookupError("Queue item not found")
        item = dict(row)
        if not item["owner_approved"]:
            raise PermissionError("Owner approval required before publishing (403 Approval Gate).")
        video_path = ""
        if item["content_item_id"]:
            c = conn.execute("SELECT video_path FROM content_items WHERE id = ?", (item["content_item_id"],)).fetchone()
            if c:
                video_path = c["video_path"]
    if item["dry_run"]:
        result = {"ok": True, "external_id": f"DRYRUN-{item['platform'].upper()}-{item_id}", "detail": {"mode": "dry_run", "quota_units_used": 0}}
        status = "dry_run_done"
    else:
        result = _youtube_live_upload(item, video_path, db_path) if item["platform"] == "youtube" else _meta_live_check(item["platform"], db_path)
        status = "published" if result.get("ok") else "failed"
    attempts = int(item["attempts"]) + 1
    err = "" if result.get("ok") else str(result.get("error", ""))
    with connect(db_path) as conn:
        conn.execute("UPDATE publish_queue SET status = ?, attempts = ?, last_error = ?, external_id = ?, response_json = ?, updated_at = ? WHERE id = ?", (status, attempts, err[:300], str(result.get("external_id", "")), json.dumps(result, ensure_ascii=False), utc_now(), item_id))
        updated = conn.execute("SELECT * FROM publish_queue WHERE id = ?", (item_id,)).fetchone()
    log_audit("publish_executed", target=f"{item['platform']}:{item['title']}", severity="info" if result.get("ok") else "warn", detail={"status": status, "dry_run": bool(item["dry_run"]), "error": err})
    out = dict(updated); out["response"] = result; out["dry_run"] = bool(out["dry_run"]); out["owner_approved"] = bool(out["owner_approved"])
    return out

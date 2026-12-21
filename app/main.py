"""FastAPI entrypoint for Autonomous AI Social Media Growth OS (v2.0)."""
from __future__ import annotations

import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import config
from app.audit import create_backup, list_audit_logs, log_audit
from app.database import get_quota_usage, get_setting, set_setting
from app.migrations import run_migrations
from app.security import get_secret, list_masked_secrets, set_secret, verify_admin_passcode
from app.services import ai_brain, analytics_engine, content_intel, memory_engine, providers, publishing, video_studio

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    run_migrations()
    yield


app = FastAPI(title=config.APP_NAME, version=config.APP_VERSION, lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.ALLOWED_ORIGINS, allow_credentials=False, allow_methods=["*"], allow_headers=["*"])


class LoginPayload(BaseModel):
    passcode: str


class ProfilePayload(BaseModel):
    niche: str = "Mystery & Growth Shorts"
    language: str = "Hinglish"
    goals: str = "Grow YouTube, Instagram, and Facebook audiences with data-driven short-form videos"
    default_hour_ist: int = Field(default=19, ge=0, le=23)
    automation_mode: str = "approval_required"
    gemini_model: str = "gemini-2.0-flash"


class SecretsPayload(BaseModel):
    secrets: dict[str, str] = Field(default_factory=dict)


class PlatformConnectPayload(BaseModel):
    account_name: str
    account_id: str = ""
    handle: str = ""


class ProviderCreatePayload(BaseModel):
    name: str
    category: str
    provider_type: str
    endpoint_url: str = ""
    model_name: str = ""
    auth_header_name: str = "Authorization"
    api_key: str = ""
    is_preferred: bool = False
    priority: int = 10


class ProviderUpdatePayload(BaseModel):
    enabled: bool | None = None
    is_preferred: bool | None = None
    priority: int | None = None
    api_key: str | None = None
    endpoint_url: str | None = None
    model_name: str | None = None


class MemoryCreatePayload(BaseModel):
    category: str
    title: str
    content: str
    source: str = "user"
    importance: int = Field(default=3, ge=1, le=5)


class MemoryUpdatePayload(BaseModel):
    title: str | None = None
    content: str | None = None
    importance: int | None = Field(default=None, ge=1, le=5)
    active: bool | None = None


class StrategyPayload(BaseModel):
    horizon: str = "weekly"
    platform: str = "all"
    niche: str = ""
    language: str = "Hinglish"


class StrategyOutcomePayload(BaseModel):
    outcome: dict[str, Any]


class ContentIntelPayload(BaseModel):
    topic: str
    niche: str = ""
    language: str = "Hinglish"
    duration_sec: int = Field(default=20, ge=10, le=180)
    workflow_mode: str = "text_to_video"


class VideoProducePayload(BaseModel):
    title: str
    hook_0_2s: str = ""
    script: str
    content_type: str = "short_video"
    workflow_mode: str = "text_to_video"
    aspect_ratio: str = "9:16"
    duration_sec: int = Field(default=16, ge=12, le=60)
    hashtags: list[str] = Field(default_factory=list)
    description: str = ""
    provider_id: int | None = None
    mcp_tool_name: str = "generate_video"


class EnqueuePayload(BaseModel):
    content_item_id: int | None = None
    platforms: list[str]
    title: str
    caption: str = ""
    tags: list[str] = Field(default_factory=list)
    scheduled_at: str = ""
    dry_run: bool = True


class MetricPayload(BaseModel):
    platform: str
    content_id: str = ""
    title: str = ""
    category: str = "general"
    views: int = 0
    reach: int = 0
    impressions: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    watch_time_min: float = 0.0
    avg_watch_pct: float = 0.0
    hook_hold_pct: float = 0.0
    ctr_pct: float = 0.0
    duration_sec: float = 20.0
    published_hour_ist: int = 19
    is_demo: bool = False


@app.get("/api/v1/health")
def health():
    return {"ok": True, "app": config.APP_NAME, "version": config.APP_VERSION}


@app.post("/api/v1/auth/login")
def login(payload: LoginPayload):
    if not config.ADMIN_PASSCODE:
        return {"ok": True, "token": "", "note": "No ADMIN_PASSCODE configured."}
    tok = verify_admin_passcode(payload.passcode)
    if not tok:
        raise HTTPException(status_code=401, detail="Invalid passcode")
    return {"ok": True, "token": tok}


@app.get("/api/v1/command-center")
def command_center():
    analysis = analytics_engine.analyze_channels()
    accts = publishing.list_accounts()
    all_provs = providers.list_providers()
    queue = publishing.list_queue(limit=50)
    content = video_studio.list_content_items(limit=20)
    decisions = ai_brain.list_decisions(limit=8)
    failed_items = [q for q in queue if q["status"] == "failed"]
    checks = [
        {"name": "AI Model Key (Brain)", "ok": bool(get_secret("gemini_api_key")) or any(p["category"] == "ai_model" and p["enabled"] and p["has_api_key"] for p in all_provs), "detail": "Live AI ready" if bool(get_secret("gemini_api_key")) else "Rule-based fallback active"},
        {"name": "YouTube Account", "ok": any(a["platform"] == "youtube" and (a["connected"] or a["has_token"]) for a in accts), "detail": "Configured" if any(a["platform"] == "youtube" and (a["connected"] or a["has_token"]) for a in accts) else "Not connected"},
        {"name": "Instagram Account", "ok": any(a["platform"] == "instagram" and (a["connected"] or a["has_token"]) for a in accts), "detail": "Configured" if any(a["platform"] == "instagram" and (a["connected"] or a["has_token"]) for a in accts) else "Not connected"},
        {"name": "Facebook Page", "ok": any(a["platform"] == "facebook" and (a["connected"] or a["has_token"]) for a in accts), "detail": "Configured" if any(a["platform"] == "facebook" and (a["connected"] or a["has_token"]) for a in accts) else "Not connected"},
        {"name": "Video Engine (FFmpeg / MCP)", "ok": bool(shutil.which("ffmpeg")) or any(p["category"] in {"video_gen", "mcp"} and p["enabled"] for p in all_provs), "detail": "FFmpeg ready" if shutil.which("ffmpeg") else "External only"},
    ]
    return {
        "app": config.APP_NAME, "version": config.APP_VERSION,
        "readiness_score": round(sum(1 for c in checks if c["ok"]) / len(checks) * 100),
        "checks": checks,
        "summary": {
            "total_views": analysis["combined"]["total_views"], "avg_engagement_pct": analysis["combined"]["avg_engagement_rate_pct"],
            "real_metrics": analysis["total_real_samples"], "content_items": len(content),
            "pending_approvals": sum(1 for q in queue if q["status"] == "pending_approval"),
            "failed_tasks": len(failed_items), "providers_active": sum(1 for p in all_provs if p["enabled"]),
            "memories_count": len(memory_engine.list_memories()),
        },
        "quota": {"ai_calls_today": get_quota_usage("ai_calls"), "ai_daily_cap": config.AI_DAILY_CALL_LIMIT, "youtube_units_today": get_quota_usage("youtube_units"), "youtube_daily_cap": config.YOUTUBE_DAILY_QUOTA_LIMIT},
        "confidence_warning": analysis["confidence_warning"], "recent_decisions": decisions, "failed_items": failed_items[:5],
    }


@app.get("/api/v1/system/audit")
def get_audit():
    return {"logs": list_audit_logs(limit=100)}


@app.post("/api/v1/system/backup")
def trigger_backup():
    return create_backup()


@app.get("/api/v1/profile")
def get_profile():
    p = get_setting("channel_profile", {"niche": "Mystery & Growth Shorts", "language": "Hinglish", "goals": "Grow YouTube, Instagram, and Facebook audiences", "default_hour_ist": 19, "automation_mode": "approval_required"})
    p["gemini_model"] = get_setting("gemini_model", "gemini-2.0-flash")
    return p


@app.post("/api/v1/profile")
def save_profile(payload: ProfilePayload):
    data = payload.model_dump()
    model = data.pop("gemini_model", "gemini-2.0-flash")
    set_setting("channel_profile", data); set_setting("gemini_model", model)
    memory_engine.add_memory(category="objective", title="Updated Channel Profile & Goal", content=f"Niche: {data['niche']} | Language: {data['language']} | Goal: {data['goals']}", source="onboarding", importance=5)
    log_audit("profile_updated", target=data["niche"], detail={"automation_mode": data["automation_mode"]})
    return {"ok": True, "profile": {**data, "gemini_model": model}}


@app.get("/api/v1/secrets")
def get_secrets():
    return {"secrets": list_masked_secrets()}


@app.post("/api/v1/secrets")
def save_secrets(payload: SecretsPayload):
    updated = []
    for k, v in payload.secrets.items():
        ck = k.strip()
        if ck and v is not None and str(v).strip():
            set_secret(ck, str(v).strip()); updated.append(ck)
    if updated:
        log_audit("secrets_updated", detail={"keys": updated})
    return {"ok": True, "updated": updated, "secrets": list_masked_secrets()}


@app.get("/api/v1/brain/decisions")
def get_decisions():
    return {"decisions": ai_brain.list_decisions(limit=40)}


@app.get("/api/v1/memories")
def get_memories(category: str | None = None):
    return {"memories": memory_engine.list_memories(category=category)}


@app.post("/api/v1/memories")
def create_memory(payload: MemoryCreatePayload):
    try:
        return {"ok": True, "memory": memory_engine.add_memory(**payload.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/v1/memories/{memory_id}")
def edit_memory(memory_id: int, payload: MemoryUpdatePayload):
    try:
        return {"ok": True, "memory": memory_engine.update_memory(memory_id, **payload.model_dump())}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.delete("/api/v1/memories/{memory_id}")
def remove_memory(memory_id: int):
    try:
        memory_engine.delete_memory(memory_id); return {"ok": True}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/channels")
def get_channels():
    return {"channels": publishing.list_accounts()}


@app.post("/api/v1/channels/{platform}/connect")
def connect_channel(platform: str, payload: PlatformConnectPayload):
    try:
        return {"ok": True, "channel": publishing.connect_account(platform, payload.account_name, payload.account_id, payload.handle)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/channels/{platform}/disconnect")
def disconnect_channel(platform: str):
    try:
        return {"ok": True, "channel": publishing.disconnect_account(platform)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/analytics")
def get_analytics(include_demo: bool = False):
    return {"analysis": analytics_engine.analyze_channels(), "metrics": analytics_engine.list_metrics(include_demo=include_demo, limit=150)}


@app.post("/api/v1/analytics")
def add_metric(payload: MetricPayload):
    try:
        mid = analytics_engine.record_metric(**payload.model_dump())
        log_audit("metric_recorded", target=payload.platform, detail={"views": payload.views, "is_demo": payload.is_demo})
        return {"ok": True, "id": mid}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/strategies")
def get_strategies():
    return {"strategies": ai_brain.list_strategies(limit=25)}


@app.post("/api/v1/strategies")
def create_strategy(payload: StrategyPayload):
    try:
        return ai_brain.generate_strategy(**payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/strategies/{strategy_id}/outcome")
def save_outcome(strategy_id: int, payload: StrategyOutcomePayload):
    try:
        return ai_brain.record_strategy_outcome(strategy_id, payload.outcome)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/v1/content/generate-package")
def generate_pkg(payload: ContentIntelPayload):
    return content_intel.generate_content_package(**payload.model_dump())


@app.post("/api/v1/content/produce")
def produce_video(payload: VideoProducePayload):
    try:
        return {"ok": True, "item": video_studio.produce_content(**payload.model_dump())}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/v1/content")
def list_content():
    return {"items": video_studio.list_content_items(limit=40)}


@app.get("/api/v1/content/{item_id}/media/{kind}")
def download_media(item_id: int, kind: str):
    try:
        item = video_studio.get_content_item(item_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    mapping = {"video": (item.get("video_path", ""), "video/mp4", f"video_{item_id}.mp4"), "thumbnail": (item.get("thumbnail_path", ""), "image/png", f"thumb_{item_id}.png"), "subtitle": (item.get("subtitle_path", ""), "text/plain", f"subs_{item_id}.srt")}
    if kind not in mapping:
        raise HTTPException(status_code=400, detail="kind must be video, thumbnail, or subtitle")
    path_str, mime, fname = mapping[kind]
    if not path_str or not Path(path_str).exists():
        raise HTTPException(status_code=404, detail=f"{kind} file not available")
    return FileResponse(path_str, media_type=mime, filename=fname)


@app.get("/api/v1/publishing")
def get_queue():
    return {"queue": publishing.list_queue(limit=60)}


@app.post("/api/v1/publishing")
def enqueue(payload: EnqueuePayload):
    try:
        return {"ok": True, **publishing.enqueue(**payload.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/publishing/{item_id}/approve")
def approve(item_id: int, approved: bool = True):
    try:
        return {"ok": True, "item": publishing.approve_item(item_id, approved=approved)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/v1/publishing/{item_id}/execute")
def execute(item_id: int):
    try:
        return {"ok": True, "item": publishing.execute_item(item_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/api/v1/integrations")
def list_integrations(category: str | None = None):
    return {"providers": providers.list_providers(category=category)}


@app.post("/api/v1/integrations")
def add_integration(payload: ProviderCreatePayload):
    try:
        return {"ok": True, "provider": providers.add_provider(**payload.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/v1/integrations/{provider_id}")
def update_integration(provider_id: int, payload: ProviderUpdatePayload):
    try:
        return {"ok": True, "provider": providers.update_provider(provider_id, **payload.model_dump())}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/v1/integrations/{provider_id}/test")
def test_integration(provider_id: int):
    try:
        return providers.test_provider(provider_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.delete("/api/v1/integrations/{provider_id}")
def delete_integration(provider_id: int):
    try:
        providers.delete_provider(provider_id); return {"ok": True}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/manifest.json")
def manifest():
    return FileResponse(str(STATIC_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def sw():
    return FileResponse(str(STATIC_DIR / "sw.js"), media_type="application/javascript")


@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))

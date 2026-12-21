"""AI Video Generation Studio: multi-aspect (9:16/1:1/16:9), FFmpeg/Pillow MP4 + SRT + Thumbnail + External API/MCP."""
from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFont

from app import config
from app.audit import log_audit
from app.database import connect, utc_now
from app.security import content_fingerprint, decrypt_text
from app.services import content_intel, mcp_client, providers

ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {"9:16": (720, 1280), "1:1": (900, 900), "16:9": (1280, 720)}


def _load_font(size: int) -> ImageFont.ImageFont:
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _render_card(out_path: Path, headline: str, body: str, badge: str, palette: tuple[tuple[int, int, int], tuple[int, int, int]], width: int, height: int) -> None:
    top_rgb, bot_rgb = palette
    img = Image.new("RGB", (width, height), top_rgb)
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        draw.line([(0, y), (width, y)], fill=(int(top_rgb[0] * (1 - t) + bot_rgb[0] * t), int(top_rgb[1] * (1 - t) + bot_rgb[1] * t), int(top_rgb[2] * (1 - t) + bot_rgb[2] * t)))
    pad_x, pad_y = int(width * 0.08), int(height * 0.14)
    draw.rounded_rectangle([pad_x, pad_y, width - pad_x, height - pad_y], radius=32, fill=(11, 17, 32), outline=(99, 102, 241), width=4)
    f_badge = _load_font(max(20, int(min(width, height) * 0.036)))
    f_head = _load_font(max(34, int(min(width, height) * 0.068)))
    f_body = _load_font(max(24, int(min(width, height) * 0.044)))
    f_foot = _load_font(max(18, int(min(width, height) * 0.028)))
    draw.rounded_rectangle([pad_x + 36, pad_y + 42, pad_x + 280, pad_y + 92], radius=22, fill=(99, 102, 241))
    draw.text((pad_x + 56, pad_y + 52), badge[:16].upper(), fill=(255, 255, 255), font=f_badge)
    yc = pad_y + 132
    for line in textwrap.wrap(headline or "GrowthOS AI", width=18 if width <= height else 28)[:4]:
        draw.text((pad_x + 38, yc), line, fill=(248, 250, 252), font=f_head)
        yc += int(f_head.size * 1.24)
    draw.rectangle([pad_x + 38, yc + 12, width - pad_x - 38, yc + 18], fill=(56, 189, 248))
    yc += 46
    for line in textwrap.wrap(body or "", width=24 if width <= height else 38)[:6]:
        draw.text((pad_x + 38, yc), line, fill=(203, 213, 225), font=f_body)
        yc += int(f_body.size * 1.32)
    draw.text((pad_x + 38, height - pad_y - 54), "Autonomous AI Growth OS", fill=(148, 163, 184), font=f_foot)
    img.save(out_path, format="PNG")


def _write_srt(out_path: Path, slides: list[tuple[str, str, str]], sec_each: float) -> None:
    def fmt(t: float) -> str:
        ms = int((t - int(t)) * 1000)
        return f"{int(t)//3600:02d}:{(int(t)//60)%60:02d}:{int(t)%60:02d},{ms:03d}"
    blocks = [f"{i}\n{fmt((i-1)*sec_each)} --> {fmt(i*sec_each)}\n{h}\n{b}\n" for i, (_, h, b) in enumerate(slides, 1)]
    out_path.write_text("\n".join(blocks), encoding="utf-8")


def inspect_video(file_path: str | Path, expected_aspect: str = "9:16") -> dict[str, Any]:
    p = Path(file_path)
    if not p.exists():
        return {"ok": False, "score": 0, "issues": ["Video file missing"]}
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        size_kb = round(p.stat().st_size / 1024, 1)
        return {"ok": size_kb > 10, "score": 75 if size_kb > 10 else 20, "file_size_kb": size_kb, "issues": []}
    proc = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,duration", "-show_entries", "format=duration,size", "-of", "json", str(p)], capture_output=True, text=True, timeout=15, check=False)
    data = json.loads(proc.stdout or "{}")
    st = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    w, h = int(st.get("width") or 0), int(st.get("height") or 0)
    dur = float(st.get("duration") or fmt.get("duration") or 0.0)
    size_kb = round(int(fmt.get("size") or p.stat().st_size) / 1024, 1)
    issues, score = [], 100
    if expected_aspect == "9:16" and not (h > w > 0):
        issues.append(f"Expected vertical 9:16, got {w}x{h}"); score -= 35
    elif expected_aspect == "16:9" and not (w > h > 0):
        issues.append(f"Expected horizontal 16:9, got {w}x{h}"); score -= 35
    if dur < 5:
        issues.append(f"Duration too short ({dur:.1f}s)"); score -= 25
    return {"ok": score >= 70, "score": max(0, score), "width": w, "height": h, "aspect_ratio": expected_aspect, "duration_sec": round(dur, 2), "file_size_kb": size_kb, "issues": issues}


def _render_local_bundle(title: str, hook: str, script: str, aspect_ratio: str, duration_sec: int) -> tuple[Path, Path, Path, dict[str, Any]]:
    width, height = ASPECT_DIMENSIONS.get(aspect_ratio, ASPECT_DIMENSIONS["9:16"])
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
    work = config.MEDIA_DIR / f"tmp_{stamp}"
    work.mkdir(parents=True, exist_ok=True)
    parts = [s.strip() for s in script.replace("!", ". ").replace("?", ". ").split(".") if s.strip()] or [hook or title]
    slides = [
        ("HOOK 0-3s", hook or title, parts[0]),
        ("INSIGHT", title, parts[1] if len(parts) > 1 else parts[0]),
        ("TWIST", "Main Detail", parts[2] if len(parts) > 2 else "Watch carefully for the payoff."),
        ("CTA", "Next Part?", "Comment 'YES' & follow for more!"),
    ]
    palettes = [((15, 23, 42), (49, 46, 129)), ((17, 24, 39), (15, 118, 110)), ((24, 24, 27), (109, 40, 217)), ((15, 23, 42), (3, 105, 161))]
    sec_each = max(3.0, round(max(12, min(60, duration_sec)) / 4.0, 2))
    concat_txt = work / "slides.txt"
    lines = []
    for idx, ((badge, head, body), pal) in enumerate(zip(slides, palettes), start=1):
        img = work / f"s_{idx}.png"
        _render_card(img, head, body, badge, pal, width, height)
        lines.extend([f"file '{img.as_posix()}'", f"duration {sec_each}"])
    lines.append(f"file '{(work / 's_4.png').as_posix()}'")
    concat_txt.write_text("\n".join(lines), encoding="utf-8")

    mp4_path = config.MEDIA_DIR / f"video_{stamp}.mp4"
    thumb_path = config.MEDIA_DIR / f"thumb_{stamp}.png"
    srt_path = config.MEDIA_DIR / f"subs_{stamp}.srt"
    _render_card(thumb_path, hook or title, title, aspect_ratio, palettes[0], width, height)
    _write_srt(srt_path, slides, sec_each)

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError("FFmpeg not installed on this server")
    proc = subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-vsync", "vfr", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-movflags", "+faststart", str(mp4_path)], capture_output=True, text=True, timeout=60, check=False)
    shutil.rmtree(work, ignore_errors=True)
    if proc.returncode != 0 or not mp4_path.exists():
        raise RuntimeError(f"FFmpeg render failed: {proc.stderr[-250:]}")
    return mp4_path, thumb_path, srt_path, inspect_video(mp4_path, aspect_ratio)


def produce_content(*, title: str, hook_0_2s: str = "", script: str, content_type: str = "short_video", workflow_mode: str = "text_to_video", aspect_ratio: str = "9:16", duration_sec: int = 16, hashtags: list[str] | None = None, description: str = "", provider_id: int | None = None, mcp_tool_name: str = "generate_video", db_path: Path | None = None) -> dict[str, Any]:
    aspect = aspect_ratio if aspect_ratio in ASPECT_DIMENSIONS else "9:16"
    quality = content_intel.detect_duplicate_or_low_quality(title, script, db_path)
    c_hash = content_fingerprint(title, hook_0_2s, aspect)
    prov_row = None
    if provider_id:
        with connect(db_path) as conn:
            prov_row = conn.execute("SELECT * FROM providers WHERE id = ?", (provider_id,)).fetchone()
    else:
        pref = providers.get_preferred_provider("video_gen", db_path)
        if pref:
            with connect(db_path) as conn:
                prov_row = conn.execute("SELECT * FROM providers WHERE id = ?", (pref["id"],)).fetchone()
    ptype = prov_row["provider_type"] if prov_row else "local_ffmpeg"
    pname = prov_row["name"] if prov_row else "Built-in Free Local Studio"
    video_path = thumb_path = srt_path = ""
    meta: dict[str, Any] = {"provider_name": pname, "workflow_mode": workflow_mode}
    status, actual_dur = "ready", float(duration_sec)
    q_score, q_issues = quality["quality_score"], list(quality["issues"])

    if ptype == "mcp_http" and prov_row:
        tok = decrypt_text(prov_row["encrypted_api_key"])
        res = mcp_client.call_tool(prov_row["endpoint_url"], mcp_tool_name or "generate_video", {"title": title, "prompt": f"{hook_0_2s}\n{script}", "aspect_ratio": aspect, "duration": duration_sec, "mode": workflow_mode}, prov_row["auth_header_name"], tok)
        providers.record_provider_outcome(prov_row["id"], res["ok"], res["error"], db_path)
        meta["mcp_result"] = res; status = "rendering" if res["ok"] else "failed"
    elif ptype == "custom_rest" and prov_row:
        tok = decrypt_text(prov_row["encrypted_api_key"])
        headers = {"Content-Type": "application/json"}
        if tok:
            headers[prov_row["auth_header_name"] or "Authorization"] = f"Bearer {tok}"
        try:
            with httpx.Client(timeout=45.0) as client:
                r = client.post(prov_row["endpoint_url"], headers=headers, json={"prompt": f"{hook_0_2s}\n{script}", "aspect_ratio": aspect, "duration": duration_sec, "mode": workflow_mode, "model": prov_row["model_name"]})
            ok = 200 <= r.status_code < 300
            providers.record_provider_outcome(prov_row["id"], ok, "" if ok else f"HTTP {r.status_code}", db_path)
            meta["api_response"] = r.text[:800]; status = "rendering" if ok else "failed"
        except Exception as exc:
            providers.record_provider_outcome(prov_row["id"], False, str(exc), db_path)
            meta["error"] = str(exc); status = "failed"
    else:
        mp4, thumb, srt, health = _render_local_bundle(title, hook_0_2s, script, aspect, duration_sec)
        video_path, thumb_path, srt_path = str(mp4), str(thumb), str(srt)
        actual_dur = float(health.get("duration_sec") or duration_sec)
        meta["health"] = health
        q_score = min(q_score, int(health.get("score", 80)))
        q_issues.extend(health.get("issues", []))
        if prov_row:
            providers.record_provider_outcome(prov_row["id"], True, "", db_path)
        status = "ready" if health.get("ok", True) else "warning"

    now = utc_now()
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO content_items
                (title, content_type, workflow_mode, hook_0_2s, script, description,
                 hashtags_json, aspect_ratio, duration_sec, provider_used,
                 video_path, thumbnail_path, subtitle_path, content_hash,
                 quality_score, quality_issues_json, status, meta_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title.strip(), content_type, workflow_mode, hook_0_2s.strip(), script.strip(), description.strip(), json.dumps(hashtags or [], ensure_ascii=False), aspect, actual_dur, pname, video_path, thumb_path, srt_path, c_hash, q_score, json.dumps(q_issues, ensure_ascii=False), status, json.dumps(meta, ensure_ascii=False), now, now),
        )
        cid = int(cur.lastrowid)
    log_audit("content_produced", target=title.strip(), detail={"id": cid, "status": status, "aspect": aspect, "provider": pname})
    return get_content_item(cid, db_path)


def get_content_item(item_id: int, db_path: Path | None = None) -> dict[str, Any]:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM content_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise LookupError("Content item not found")
    item = dict(row)
    item["hashtags"] = json.loads(item.pop("hashtags_json") or "[]")
    item["storyboard"] = json.loads(item.pop("storyboard_json") or "[]")
    item["quality_issues"] = json.loads(item.pop("quality_issues_json") or "[]")
    item["meta"] = json.loads(item.pop("meta_json") or "{}")
    item["video_url"] = f"/api/v1/content/{item['id']}/media/video" if item.get("video_path") else ""
    item["thumbnail_url"] = f"/api/v1/content/{item['id']}/media/thumbnail" if item.get("thumbnail_path") else ""
    item["subtitle_url"] = f"/api/v1/content/{item['id']}/media/subtitle" if item.get("subtitle_path") else ""
    return item


def list_content_items(limit: int = 40, db_path: Path | None = None) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM content_items ORDER BY id DESC LIMIT ?", (max(1, min(100, limit)),)).fetchall()]
    return [get_content_item(i, db_path) for i in ids]

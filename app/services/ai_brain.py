"""Central AI Brain & Growth Strategy Engine (multi-provider, explainable decisions, memory-aware)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx

from app import config
from app.audit import log_audit
from app.database import add_quota_usage, connect, get_quota_usage, get_setting, utc_now
from app.security import decrypt_text, get_secret
from app.services import analytics_engine, memory_engine, providers


def _extract_json(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
            return data if isinstance(data, dict) else None
        except Exception:
            return None


def call_ai_json(prompt: str, db_path: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    used = get_quota_usage("ai_calls", db_path)
    if used >= config.AI_DAILY_CALL_LIMIT:
        return None, f"quota_cap:{used}/{config.AI_DAILY_CALL_LIMIT}"

    candidates = [p for p in providers.list_providers("ai_model", db_path) if p["enabled"]]
    for prov in candidates:
        with connect(db_path) as conn:
            row = conn.execute("SELECT encrypted_api_key FROM providers WHERE id = ?", (prov["id"],)).fetchone()
        api_key = decrypt_text(row["encrypted_api_key"]) if row else ""
        if not api_key:
            continue
        if prov["provider_type"] == "gemini":
            res, src = _call_gemini(prompt, api_key, prov["model_name"] or "gemini-2.0-flash", db_path)
            providers.record_provider_outcome(prov["id"], res is not None, "" if res else src, db_path)
            if res:
                return res, f"provider:{prov['name']}"
        elif prov["provider_type"] == "openai_compat" and prov["endpoint_url"]:
            res, src = _call_openai_compat(prompt, api_key, prov["endpoint_url"], prov["model_name"] or "gpt-4o-mini", db_path)
            providers.record_provider_outcome(prov["id"], res is not None, "" if res else src, db_path)
            if res:
                return res, f"provider:{prov['name']}"

    direct_gemini = get_secret("gemini_api_key", db_path)
    if direct_gemini:
        model = get_setting("gemini_model", "gemini-2.0-flash", db_path) or "gemini-2.0-flash"
        res, src = _call_gemini(prompt, direct_gemini, model, db_path)
        if res:
            return res, "gemini_vault_live"
        return None, f"rule_fallback ({src})"

    return None, "rule_fallback (no_ai_key)"


def _call_gemini(prompt: str, api_key: str, model: str, db_path: Path | None) -> tuple[dict[str, Any] | None, str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.65, "responseMimeType": "application/json"},
    }
    try:
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(url, params={"key": api_key}, json=payload)
        add_quota_usage("ai_calls", 1, db_path)
        if resp.status_code != 200:
            return None, f"gemini_http_{resp.status_code}"
        parts = resp.json().get("candidates", [{}])[0].get("content", {}).get("parts", [{}])
        parsed = _extract_json(parts[0].get("text", ""))
        return (parsed, "gemini_live") if parsed else (None, "invalid_json")
    except Exception as exc:
        return None, f"gemini_err_{exc.__class__.__name__}"


def _call_openai_compat(prompt: str, api_key: str, endpoint_url: str, model: str, db_path: Path | None) -> tuple[dict[str, Any] | None, str]:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Respond with strict valid JSON only."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.65,
    }
    try:
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(endpoint_url, headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, json=payload)
        add_quota_usage("ai_calls", 1, db_path)
        if resp.status_code != 200:
            return None, f"oai_http_{resp.status_code}"
        parsed = _extract_json(resp.json()["choices"][0]["message"]["content"])
        return (parsed, "openai_compat_live") if parsed else (None, "invalid_json")
    except Exception as exc:
        return None, f"oai_err_{exc.__class__.__name__}"


def log_decision(*, decision_type: str, title: str, rationale: str, priority: str = "medium", expected_impact: str = "", payload: dict[str, Any] | None = None, provider_used: str = "rule_fallback", requires_approval: bool = False, db_path: Path | None = None) -> int:
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO ai_decisions
                (decision_type, title, rationale, priority, expected_impact,
                 payload_json, provider_used, requires_approval, approval_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (decision_type, title, rationale, priority, expected_impact, json.dumps(payload or {}, ensure_ascii=False), provider_used, 1 if requires_approval else 0, "pending" if requires_approval else "auto", utc_now()),
        )
        return int(cur.lastrowid)


def list_decisions(limit: int = 30, db_path: Path | None = None) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM ai_decisions ORDER BY id DESC LIMIT ?", (max(1, min(100, limit)),)).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["payload"] = json.loads(item.pop("payload_json") or "{}")
        item["requires_approval"] = bool(item["requires_approval"])
        out.append(item)
    return out


def _rule_strategy(horizon: str, niche: str, platform: str, analysis: dict[str, Any]) -> dict[str, Any]:
    weak = analysis["weak_spots"][0] if analysis["weak_spots"] else {"area": "Consistency", "action": "Keep daily cadence"}
    best_hr = analysis["combined"]["best_hour_ist"]
    if horizon == "daily":
        items = [
            {"slot": f"{best_hr:02d}:00 IST", "platform": "youtube", "task": f"Publish 1 tight 20s {niche} Short fixing {weak['area']}", "priority": "high"},
            {"slot": f"{(best_hr + 1) % 24:02d}:00 IST", "platform": "instagram", "task": "Cross-post adapted 9:16 Reel with fresh hook caption", "priority": "medium"},
            {"slot": f"{(best_hr + 2) % 24:02d}:00 IST", "platform": "facebook", "task": "Publish Facebook Reel + pin debate question comment", "priority": "medium"},
        ]
    elif horizon == "monthly":
        items = [
            {"week": 1, "focus": f"Baseline fix: {weak['area']}", "experiment": "Test 3 distinct 0-2s opening hook styles"},
            {"week": 2, "focus": "Format Lock", "experiment": "Scale top 2 retention winners into 2-part mini series"},
            {"week": 3, "focus": "Cross-platform Adaptation", "experiment": "Tailor captions/thumbnails separately for YT, IG, FB"},
            {"week": 4, "focus": "Audit & Pivot", "experiment": "Retire lowest-performing category; double down on top CTR/watch%"},
        ]
    else:
        angles = ["Myth Break", "Hidden Story", "Quick 3 Tips", "Before vs After", "Viewer Q&A", "Twist Ending", "Part 2 Tease"]
        items = [
            {"day": i + 1, "topic": f"{niche}: {ang}", "hook_0_2s": f"Ruko! {ang} ke baare mein ye sach dekho", "best_time_ist": f"{best_hr:02d}:00", "platforms": ["youtube", "instagram", "facebook"] if platform == "all" else [platform]}
            for i, ang in enumerate(angles)
        ]

    return {
        "executive_summary": f"Focus on '{weak['area']}' using evidence-backed iterations — no fabricated viral guarantees.",
        "rationale": f"Chosen because analytics diagnosis flagged: {weak.get('finding', weak['action'])}",
        "platform_notes": {
            "youtube": "Prioritize Shorts 9:16 hook + searchable title (<90 chars).",
            "instagram": "Use clean vertical cover, crisp on-screen captions, and save-worthy takeaway.",
            "facebook": "Strong first-frame caption for muted autoplay + comment prompt.",
        },
        "items": items,
        "experiments": [{"name": "Hook A/B Test", "metric": "hook_hold_pct", "target": "Compare question hook vs visual-reveal hook across 6 videos"}],
    }


def generate_strategy(horizon: str = "weekly", platform: str = "all", niche: str = "", language: str = "Hinglish", db_path: Path | None = None) -> dict[str, Any]:
    hz = horizon.strip().lower()
    if hz not in {"daily", "weekly", "monthly"}:
        raise ValueError("horizon must be daily, weekly, or monthly")
    plat = platform.strip().lower()
    if plat not in {"all", "youtube", "instagram", "facebook"}:
        raise ValueError("platform must be all, youtube, instagram, or facebook")

    profile = get_setting("channel_profile", {}, db_path) or {}
    final_niche = (niche or profile.get("niche") or "Short-Form Educational/Mystery").strip()
    final_lang = (language or profile.get("language") or "Hinglish").strip()
    analysis = analytics_engine.analyze_channels(db_path)
    mem_ctx = memory_engine.get_memory_context_text(10, db_path)

    prompt = (
        f"You are the AI CEO of an autonomous 3-platform social media growth OS (YouTube, Instagram, Facebook).\n"
        f"Horizon: {hz}\nPlatform scope: {plat}\nNiche: {final_niche}\nLanguage: {final_lang}\n"
        f"Memory context:\n{mem_ctx}\n\nChannel analytics:\n{json.dumps(analysis, ensure_ascii=False)}\n\n"
        f"Never guarantee viral results or invent predictions. Return STRICT JSON:\n"
        f'{{"executive_summary":"string","rationale":"string","platform_notes":{{"youtube":"","instagram":"","facebook":""}},'
        f'"items":[{{"title":"string","hook_0_2s":"string","best_time_ist":"19:00","priority":"high"}}],'
        f'"experiments":[{{"name":"string","metric":"string","target":"string"}}]}}'
    )

    ai_json, source = call_ai_json(prompt, db_path)
    plan_data = ai_json if (ai_json and ai_json.get("items")) else _rule_strategy(hz, final_niche, plat, analysis)
    now = utc_now()
    title = f"{hz.title()} Strategy — {final_niche} ({plat})"
    with connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO strategies (horizon, title, platform, plan_json, source, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'active', ?, ?)",
            (hz, title, plat, json.dumps(plan_data, ensure_ascii=False), source, now, now),
        )
        sid = int(cur.lastrowid)

    decision_id = log_decision(
        decision_type=f"{hz}_plan", title=title, rationale=plan_data.get("rationale", analysis["diagnosis"]["why"]),
        priority="high", expected_impact="Improves weakest funnel metric identified in analytics; tracked via experiments.",
        payload={"strategy_id": sid, "confidence_level": analysis["confidence_level"]}, provider_used=source, db_path=db_path,
    )
    log_audit("strategy_generated", target=title, detail={"horizon": hz, "source": source, "decision_id": decision_id})
    return {"id": sid, "decision_id": decision_id, "horizon": hz, "platform": plat, "title": title, "source": source, "confidence_warning": analysis["confidence_warning"], "plan": plan_data}


def list_strategies(limit: int = 20, db_path: Path | None = None) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM strategies ORDER BY id DESC LIMIT ?", (max(1, min(100, limit)),)).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["plan"] = json.loads(item.pop("plan_json") or "{}")
        item["actual_outcome"] = json.loads(item.pop("actual_outcome_json") or "{}")
        out.append(item)
    return out


def record_strategy_outcome(strategy_id: int, outcome: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    with connect(db_path) as conn:
        row = conn.execute("SELECT title FROM strategies WHERE id = ?", (strategy_id,)).fetchone()
        if not row:
            raise LookupError("Strategy not found")
        conn.execute("UPDATE strategies SET actual_outcome_json = ?, status = 'completed', updated_at = ? WHERE id = ?", (json.dumps(outcome, ensure_ascii=False), utc_now(), strategy_id))
    memory_engine.add_memory(category="experiment", title=f"Outcome: {row['title']}", content=json.dumps(outcome, ensure_ascii=False), source="ai_brain", importance=4, db_path=db_path)
    return {"ok": True, "strategy_id": strategy_id, "outcome": outcome}

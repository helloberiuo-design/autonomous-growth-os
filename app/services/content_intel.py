"""Content Intelligence Engine: opportunities, hooks/storyboards, SEO, platform adaptation, duplicate detection."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.database import connect, get_setting
from app.services import ai_brain, analytics_engine


def detect_duplicate_or_low_quality(title: str, script: str, db_path: Path | None = None) -> dict[str, Any]:
    issues: list[str] = []
    score = 100
    t_words = set(re.findall(r"[a-zA-Z0-9]+", (title or "").lower()))
    if len((title or "").strip()) < 10:
        issues.append("Title too short (<10 chars) for strong packaging.")
        score -= 20
    if len((script or "").strip()) < 35:
        issues.append("Script too thin (<35 chars); add hook + payoff.")
        score -= 25

    with connect(db_path) as conn:
        rows = conn.execute("SELECT title FROM content_items ORDER BY id DESC LIMIT 40").fetchall()
    for r in rows:
        old_words = set(re.findall(r"[a-zA-Z0-9]+", (r["title"] or "").lower()))
        if not t_words or not old_words:
            continue
        overlap = len(t_words & old_words) / max(1, len(t_words | old_words))
        if overlap >= 0.72:
            issues.append(f"High title similarity ({overlap*100:.0f}%) to existing item '{r['title']}'.")
            score -= 30
            break
    return {"quality_score": max(0, score), "issues": issues, "is_duplicate_risk": score < 75}


def generate_content_package(topic: str, niche: str = "", language: str = "Hinglish", duration_sec: int = 20, workflow_mode: str = "text_to_video", db_path: Path | None = None) -> dict[str, Any]:
    clean_topic = topic.strip() or "Untold Surprising Fact"
    profile = get_setting("channel_profile", {}, db_path) or {}
    final_niche = (niche or profile.get("niche") or "Mystery & Growth Shorts").strip()
    dur = max(10, min(180, int(duration_sec)))
    analysis = analytics_engine.analyze_channels(db_path)
    best_hr = analysis["combined"]["best_hour_ist"]

    prompt = (
        f"Act as Content Director & SEO Specialist. Create a complete {dur}s {workflow_mode} package in {language}.\n"
        f"Niche: {final_niche}\nTopic: {clean_topic}\nBest audience hour: {best_hr:02d}:00 IST\n"
        f"Return STRICT JSON:\n"
        f'{{"title":"string (<=85 chars)","hook_0_2s":"string","script":"string",'
        f'"storyboard":[{{"sec":"0-4s","caption":"string","visual_prompt":"string","sfx":"string"}}],'
        f'"voiceover_notes":"string","music_mood":"string","thumbnail_text":"string (3-4 words)",'
        f'"hashtags":["#tag1"],"platform_adaptations":{{"youtube":{{"title":"","description":""}},'
        f'"instagram":{{"caption":""}},"facebook":{{"caption":""}}}}}}'
    )

    ai_json, source = ai_brain.call_ai_json(prompt, db_path)
    if ai_json and ai_json.get("storyboard"):
        pkg = ai_json
    else:
        slug_tag = re.sub(r"[^a-zA-Z0-9]", "", final_niche)[:16] or "Growth"
        pkg = {
            "title": f"{clean_topic[:68]} — Watch Till End!",
            "hook_0_2s": "Ruko! Ye baat 99% logon ko nahi pata...",
            "script": f"Ruko! {clean_topic} ke baare mein ye detail zyada tar log miss kar dete hain. Asli twist iske peeche chhupa hai. Agar iska Part 2 chahiye to comment mein YES likho!",
            "storyboard": [
                {"sec": "0-4s", "caption": f"Ruko! {clean_topic[:24]}", "visual_prompt": "High-contrast dramatic zoom opener", "sfx": "bass_hit"},
                {"sec": "4-10s", "caption": "Asli raaz yahan chhupa hai", "visual_prompt": "Clean reveal frame with cyan accent lighting", "sfx": "whoosh"},
                {"sec": "10-16s", "caption": "Ye detail sab badal deti hai", "visual_prompt": "Fast tension cut montage", "sfx": "riser"},
                {"sec": "16-20s", "caption": "Part 2? Comment YES!", "visual_prompt": "Bold dark end card with CTA arrow", "sfx": "chime"},
            ],
            "voiceover_notes": "Crisp energetic pace, brief pause after 0-2s hook.",
            "music_mood": "Subtle cinematic suspense pulse (low volume under voice).",
            "thumbnail_text": clean_topic[:22].upper(),
            "hashtags": ["#Shorts", "#Reels", f"#{slug_tag}", "#ViralIndia"],
            "platform_adaptations": {
                "youtube": {"title": f"{clean_topic[:75]} #Shorts", "description": f"{clean_topic}\nAI-assisted production.\n#Shorts #{slug_tag}"},
                "instagram": {"caption": f"{clean_topic} — aakhir tak dekho!\nSave for later & comment 'PART 2'.\n#Reels #{slug_tag}"},
                "facebook": {"caption": f"Kya aapko ye pehle pata tha? {clean_topic}\nComment mein apni rai likho!"},
            },
        }
    dup = detect_duplicate_or_low_quality(pkg.get("title", ""), pkg.get("script", ""), db_path)
    return {"source": source, "recommended_post_time_ist": f"{best_hr:02d}:00", "quality_check": dup, "package": pkg}

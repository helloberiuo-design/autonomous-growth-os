"""Channel Analysis Engine: cross-platform metrics, top/low videos, trends, and weak-spot diagnosis."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from app.database import connect, utc_now


def record_metric(
    *,
    platform: str,
    content_id: str = "",
    title: str = "",
    category: str = "general",
    views: int = 0,
    reach: int = 0,
    impressions: int = 0,
    likes: int = 0,
    comments: int = 0,
    shares: int = 0,
    watch_time_min: float = 0.0,
    avg_watch_pct: float = 0.0,
    hook_hold_pct: float = 0.0,
    ctr_pct: float = 0.0,
    duration_sec: float = 20.0,
    published_hour_ist: int = 19,
    is_demo: bool = False,
    db_path: Path | None = None,
) -> int:
    plat = platform.strip().lower()
    if plat not in {"youtube", "instagram", "facebook"}:
        raise ValueError("Platform must be youtube, instagram, or facebook")
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO analytics_metrics
                (platform, content_id, title, category, views, reach, impressions,
                 likes, comments, shares, watch_time_min, avg_watch_pct, hook_hold_pct,
                 ctr_pct, duration_sec, published_hour_ist, is_demo, recorded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plat,
                content_id.strip(),
                title.strip(),
                category.strip() or "general",
                max(0, int(views)),
                max(0, int(reach)),
                max(0, int(impressions)),
                max(0, int(likes)),
                max(0, int(comments)),
                max(0, int(shares)),
                max(0.0, float(watch_time_min)),
                max(0.0, min(100.0, float(avg_watch_pct))),
                max(0.0, min(100.0, float(hook_hold_pct))),
                max(0.0, min(100.0, float(ctr_pct))),
                max(1.0, float(duration_sec)),
                max(0, min(23, int(published_hour_ist))),
                1 if is_demo else 0,
                utc_now(),
            ),
        )
        return int(cur.lastrowid)


def list_metrics(
    include_demo: bool = False,
    platform: str | None = None,
    limit: int = 200,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if not include_demo:
        clauses.append("is_demo = 0")
    if platform:
        clauses.append("platform = ?")
        params.append(platform.strip().lower())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(500, limit)))
    with connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM analytics_metrics {where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def analyze_channels(db_path: Path | None = None) -> dict[str, Any]:
    rows = list_metrics(include_demo=False, limit=500, db_path=db_path)
    total_samples = len(rows)

    if total_samples == 0:
        return {
            "total_real_samples": 0,
            "confidence_level": "none",
            "confidence_warning": "Insufficient real data (0 videos). Connect platform OAuth or log real video metrics before trusting trend conclusions.",
            "combined": {
                "total_views": 0, "total_reach": 0, "total_impressions": 0,
                "total_watch_time_min": 0.0, "avg_views": 0.0, "avg_engagement_rate_pct": 0.0,
                "avg_hook_hold_pct": 0.0, "avg_watch_pct": 0.0, "avg_ctr_pct": 0.0, "best_hour_ist": 19,
            },
            "platforms": {}, "categories": {}, "top_videos": [], "low_videos": [],
            "diagnosis": {
                "working": [], "failing": ["No verified real performance data collected yet."],
                "why": "Analytics store has 0 real entries.",
                "improve_next": "Publish content and sync YouTube/Instagram/Facebook analytics or record real metrics.",
            },
            "weak_spots": [{"area": "Data Coverage", "severity": "high", "finding": "0 real video metrics available.", "action": "Log or sync metrics across YouTube, Instagram, and Facebook to activate evidence-based strategy."}],
        }

    total_views = sum(r["views"] for r in rows)
    total_reach = sum(r["reach"] for r in rows)
    total_imp = sum(r["impressions"] for r in rows)
    total_wt = round(sum(r["watch_time_min"] for r in rows), 1)
    eng_rates = [(r["likes"] + r["comments"] + r["shares"]) / r["views"] * 100.0 for r in rows if r["views"] > 0]
    hook_vals = [r["hook_hold_pct"] for r in rows if r["hook_hold_pct"] > 0]
    watch_vals = [r["avg_watch_pct"] for r in rows if r["avg_watch_pct"] > 0]
    ctr_vals = [r["ctr_pct"] for r in rows if r["ctr_pct"] > 0]

    avg_views = total_views / total_samples
    avg_eng = sum(eng_rates) / len(eng_rates) if eng_rates else 0.0
    avg_hook = sum(hook_vals) / len(hook_vals) if hook_vals else 0.0
    avg_watch = sum(watch_vals) / len(watch_vals) if watch_vals else 0.0
    avg_ctr = sum(ctr_vals) / len(ctr_vals) if ctr_vals else 0.0

    plat_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cat_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    hour_buckets: dict[int, list[int]] = defaultdict(list)
    for r in rows:
        plat_buckets[r["platform"]].append(r)
        cat_buckets[r["category"] or "general"].append(r)
        hour_buckets[int(r["published_hour_ist"])].append(int(r["views"]))

    platforms_out = {
        plat: {
            "videos": len(items),
            "total_views": sum(x["views"] for x in items),
            "avg_views": round(sum(x["views"] for x in items) / len(items), 1),
            "avg_engagement_pct": round(sum((x["likes"] + x["comments"] + x["shares"]) / x["views"] * 100.0 for x in items if x["views"] > 0) / max(1, sum(1 for x in items if x["views"] > 0)), 2),
        }
        for plat, items in plat_buckets.items()
    }
    categories_out = {
        cat: {"videos": len(items), "avg_views": round(sum(x["views"] for x in items) / len(items), 1)}
        for cat, items in cat_buckets.items()
    }
    best_hour = max(hour_buckets.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))[0]
    sorted_by_views = sorted(rows, key=lambda x: x["views"], reverse=True)
    top_videos = [{"title": v["title"] or v["content_id"], "platform": v["platform"], "views": v["views"], "avg_watch_pct": v["avg_watch_pct"]} for v in sorted_by_views[:3]]
    low_videos = [{"title": v["title"] or v["content_id"], "platform": v["platform"], "views": v["views"], "hook_hold_pct": v["hook_hold_pct"]} for v in sorted_by_views[-3:]]

    weak_spots, working, failing = [], [], []
    if hook_vals and avg_hook < 55:
        failing.append(f"Weak opening hook hold ({avg_hook:.1f}% vs 60% target).")
        weak_spots.append({"area": "0-2s Hook", "severity": "high", "finding": f"Average hook hold is {avg_hook:.1f}%.", "action": "Lead with immediate visual motion, tension question, or bold subtitle in frame 1."})
    elif hook_vals:
        working.append(f"Strong opening hook hold ({avg_hook:.1f}%).")
    if watch_vals and avg_watch < 45:
        failing.append(f"Low average watch retention ({avg_watch:.1f}% vs 50% target).")
        weak_spots.append({"area": "Audience Retention", "severity": "high", "finding": f"Average watch% is {avg_watch:.1f}%.", "action": "Tighten pacing to 15-22s and add a visual change every 3 seconds."})
    elif watch_vals:
        working.append(f"Healthy retention ({avg_watch:.1f}%).")
    if avg_eng < 4.0:
        failing.append(f"Below-target engagement rate ({avg_eng:.2f}% vs 4% target).")
        weak_spots.append({"area": "Engagement", "severity": "medium", "finding": f"Engagement rate is {avg_eng:.2f}%.", "action": "End with a concrete debate question or pinned comment prompt."})
    else:
        working.append(f"Solid engagement rate ({avg_eng:.2f}%).")
    if ctr_vals and avg_ctr < 4.5:
        failing.append(f"Low CTR ({avg_ctr:.1f}% vs 5%+ target).")
        weak_spots.append({"area": "Packaging / CTR", "severity": "medium", "finding": f"Average CTR is {avg_ctr:.1f}%.", "action": "Test sharper titles and higher-contrast thumbnails with fewer words."})
    if not weak_spots:
        weak_spots.append({"area": "Scaling", "severity": "low", "finding": "No critical bottleneck detected in current sample.", "action": "Double down on top-performing categories and run structured A/B hook experiments."})

    confidence_level = "high" if total_samples >= 20 else ("medium" if total_samples >= 10 else "low")
    confidence_warning = f"Low sample warning ({total_samples}/10 real videos) — treat recommendations as directional experiments, not proof." if total_samples < 10 else ""

    return {
        "total_real_samples": total_samples,
        "confidence_level": confidence_level,
        "confidence_warning": confidence_warning,
        "combined": {
            "total_views": total_views, "total_reach": total_reach, "total_impressions": total_imp,
            "total_watch_time_min": total_wt, "avg_views": round(avg_views, 1),
            "avg_engagement_rate_pct": round(avg_eng, 2), "avg_hook_hold_pct": round(avg_hook, 1),
            "avg_watch_pct": round(avg_watch, 1), "avg_ctr_pct": round(avg_ctr, 1), "best_hour_ist": best_hour,
        },
        "platforms": platforms_out, "categories": categories_out,
        "top_videos": top_videos, "low_videos": low_videos,
        "diagnosis": {"working": working or ["Collecting baseline patterns."], "failing": failing or ["No severe drop-offs flagged yet."], "why": weak_spots[0]["finding"], "improve_next": weak_spots[0]["action"]},
        "weak_spots": weak_spots,
    }

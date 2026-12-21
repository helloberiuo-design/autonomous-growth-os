"""Versioned database schema migrations for Autonomous AI Social Media Growth OS."""
from __future__ import annotations

from pathlib import Path

from app.database import connect, utc_now

MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "initial_core_schema",
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS secrets (
            key TEXT PRIMARY KEY,
            encrypted_value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS platform_accounts (
            platform TEXT PRIMARY KEY,
            account_name TEXT DEFAULT '',
            account_id TEXT DEFAULT '',
            handle TEXT DEFAULT '',
            connected INTEGER DEFAULT 0,
            auth_status TEXT DEFAULT 'disconnected',
            scopes TEXT DEFAULT '',
            followers INTEGER DEFAULT 0,
            last_synced TEXT DEFAULT '',
            capabilities_json TEXT DEFAULT '{}',
            notes TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS providers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            provider_type TEXT NOT NULL,
            endpoint_url TEXT DEFAULT '',
            model_name TEXT DEFAULT '',
            auth_header_name TEXT DEFAULT 'Authorization',
            encrypted_api_key TEXT DEFAULT '',
            enabled INTEGER DEFAULT 1,
            is_preferred INTEGER DEFAULT 0,
            priority INTEGER DEFAULT 10,
            usage_count INTEGER DEFAULT 0,
            error_count INTEGER DEFAULT 0,
            last_status TEXT DEFAULT 'untested',
            last_error TEXT DEFAULT '',
            meta_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ai_memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            source TEXT DEFAULT 'user',
            importance INTEGER DEFAULT 3,
            active INTEGER DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ai_decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            decision_type TEXT NOT NULL,
            title TEXT NOT NULL,
            rationale TEXT NOT NULL,
            priority TEXT DEFAULT 'medium',
            expected_impact TEXT DEFAULT '',
            payload_json TEXT DEFAULT '{}',
            provider_used TEXT DEFAULT 'rule_fallback',
            requires_approval INTEGER DEFAULT 0,
            approval_status TEXT DEFAULT 'auto',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS strategies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            horizon TEXT NOT NULL,
            title TEXT NOT NULL,
            platform TEXT DEFAULT 'all',
            plan_json TEXT NOT NULL,
            actual_outcome_json TEXT DEFAULT '{}',
            source TEXT NOT NULL,
            status TEXT DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS content_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content_type TEXT DEFAULT 'short_video',
            workflow_mode TEXT DEFAULT 'text_to_video',
            hook_0_2s TEXT DEFAULT '',
            script TEXT DEFAULT '',
            storyboard_json TEXT DEFAULT '[]',
            description TEXT DEFAULT '',
            hashtags_json TEXT DEFAULT '[]',
            aspect_ratio TEXT DEFAULT '9:16',
            duration_sec REAL DEFAULT 20,
            provider_used TEXT DEFAULT 'local_ffmpeg',
            video_path TEXT DEFAULT '',
            thumbnail_path TEXT DEFAULT '',
            subtitle_path TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            quality_score INTEGER DEFAULT 0,
            quality_issues_json TEXT DEFAULT '[]',
            status TEXT DEFAULT 'draft',
            meta_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS publish_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content_item_id INTEGER,
            platform TEXT NOT NULL,
            title TEXT NOT NULL,
            caption TEXT DEFAULT '',
            tags_json TEXT DEFAULT '[]',
            scheduled_at TEXT DEFAULT '',
            idempotency_key TEXT UNIQUE,
            dry_run INTEGER DEFAULT 1,
            owner_approved INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending_approval',
            attempts INTEGER DEFAULT 0,
            last_error TEXT DEFAULT '',
            external_id TEXT DEFAULT '',
            response_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (content_item_id) REFERENCES content_items(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS analytics_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            content_id TEXT DEFAULT '',
            title TEXT DEFAULT '',
            category TEXT DEFAULT 'general',
            views INTEGER DEFAULT 0,
            reach INTEGER DEFAULT 0,
            impressions INTEGER DEFAULT 0,
            likes INTEGER DEFAULT 0,
            comments INTEGER DEFAULT 0,
            shares INTEGER DEFAULT 0,
            watch_time_min REAL DEFAULT 0,
            avg_watch_pct REAL DEFAULT 0,
            hook_hold_pct REAL DEFAULT 0,
            ctr_pct REAL DEFAULT 0,
            duration_sec REAL DEFAULT 20,
            published_hour_ist INTEGER DEFAULT 19,
            is_demo INTEGER DEFAULT 0,
            recorded_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS background_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_type TEXT NOT NULL,
            status TEXT DEFAULT 'queued',
            payload_json TEXT DEFAULT '{}',
            result_json TEXT DEFAULT '{}',
            attempts INTEGER DEFAULT 0,
            max_attempts INTEGER DEFAULT 3,
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor TEXT DEFAULT 'owner',
            action TEXT NOT NULL,
            target TEXT DEFAULT '',
            severity TEXT DEFAULT 'info',
            detail_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quota_usage (
            day TEXT NOT NULL,
            service TEXT NOT NULL,
            units INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, service)
        );
        """,
    ),
]


def run_migrations(db_path: Path | None = None) -> list[int]:
    applied: list[int] = []
    with connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        existing = {
            int(r["version"])
            for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for version, name, sql in MIGRATIONS:
            if version in existing:
                continue
            conn.executescript(sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, utc_now()),
            )
            applied.append(version)

        seeds = [
            (
                "youtube",
                "youtube.readonly,youtube.upload,yt-analytics.readonly",
                '{"upload_video":true,"analytics":true,"schedule":true,"oauth_required":true}',
                "Official YouTube Data API v3 + Analytics API v2 (OAuth 2.0 required for upload & private analytics).",
            ),
            (
                "instagram",
                "instagram_basic,instagram_content_publish,instagram_manage_insights",
                '{"upload_reel_public_url":true,"analytics":true,"schedule_native":false,"oauth_required":true}',
                "Instagram Graph API requires Business/Creator account and publicly reachable HTTPS video_url for Reel publishing.",
            ),
            (
                "facebook",
                "pages_show_list,pages_read_engagement,pages_manage_posts",
                '{"upload_video":true,"analytics":true,"schedule":true,"oauth_required":true}',
                "Facebook Graph API requires a Facebook Page (separate token/permissions from Instagram).",
            ),
        ]
        for plat, scopes, caps, note in seeds:
            conn.execute(
                """
                INSERT OR IGNORE INTO platform_accounts
                    (platform, scopes, capabilities_json, notes)
                VALUES (?, ?, ?, ?)
                """,
                (plat, scopes, caps, note),
            )

        local_exists = conn.execute(
            "SELECT id FROM providers WHERE provider_type = 'local_ffmpeg'"
        ).fetchone()
        if not local_exists:
            now = utc_now()
            conn.execute(
                """
                INSERT INTO providers
                    (name, category, provider_type, enabled, is_preferred, priority, last_status, created_at, updated_at)
                VALUES (?, 'video_gen', 'local_ffmpeg', 1, 1, 100, 'ready', ?, ?)
                """,
                ("Built-in Free Local Studio (FFmpeg + Pillow)", now, now),
            )
    return applied

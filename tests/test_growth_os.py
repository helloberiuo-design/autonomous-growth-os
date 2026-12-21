"""Comprehensive automated tests for Autonomous AI Social Media Growth OS v2.0."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import config
from app.migrations import run_migrations
from app.main import app


class TestAutonomousGrowthOS(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self._orig_env = os.environ.get("VAULT_MASTER_KEY")
        os.environ["VAULT_MASTER_KEY"] = Fernet.generate_key().decode("utf-8")
        self._orig = (config.DATA_DIR, config.MEDIA_DIR, config.BACKUP_DIR, config.DB_PATH, config.VAULT_KEY_FILE)
        config.DATA_DIR = tmp
        config.MEDIA_DIR = tmp / "media"
        config.BACKUP_DIR = tmp / "backups"
        config.DB_PATH = tmp / "growth_v2.db"
        config.VAULT_KEY_FILE = tmp / ".vault_key"
        config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        run_migrations()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        config.DATA_DIR, config.MEDIA_DIR, config.BACKUP_DIR, config.DB_PATH, config.VAULT_KEY_FILE = self._orig
        if self._orig_env is None:
            os.environ.pop("VAULT_MASTER_KEY", None)
        else:
            os.environ["VAULT_MASTER_KEY"] = self._orig_env
        self._tmp.cleanup()

    def test_command_center_and_10_tab_ui(self) -> None:
        cc = self.client.get("/api/v1/command-center")
        self.assertEqual(cc.status_code, 200)
        self.assertIn("readiness_score", cc.json())
        html = self.client.get("/").text
        for label in ["Command Center", "AI Brain", "Channels", "Analytics", "Growth Strategy", "Video Studio", "Content Library", "Publishing Manager", "Integrations", "Settings"]:
            self.assertIn(label, html)

    def test_encrypted_vault_and_masking(self) -> None:
        r = self.client.post("/api/v1/secrets", json={"secrets": {"gemini_api_key": "AIzaSyTopSecretValue999"}})
        self.assertEqual(r.status_code, 200)
        info = self.client.get("/api/v1/secrets").json()["secrets"]["gemini_api_key"]
        self.assertTrue(info["configured"])
        self.assertNotIn("AIzaSyTopSecretValue999", info["masked"])

    def test_ai_memory_crud_and_decision_log(self) -> None:
        m = self.client.post("/api/v1/memories", json={"category": "pattern", "title": "Fast Hook Wins", "content": "Opening motion in 0-2s improved hold%", "importance": 5})
        self.assertEqual(m.status_code, 200)
        mid = m.json()["memory"]["id"]
        self.assertEqual(self.client.put(f"/api/v1/memories/{mid}", json={"importance": 4, "title": "Fast Hook Wins v2"}).status_code, 200)
        st = self.client.post("/api/v1/strategies", json={"horizon": "weekly", "platform": "all"})
        self.assertEqual(st.status_code, 200)
        self.assertEqual(len(self.client.get("/api/v1/brain/decisions").json()["decisions"]), 1)
        self.assertEqual(self.client.post(f"/api/v1/strategies/{st.json()['id']}/outcome", json={"outcome": {"views_lift_pct": 18}}).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/v1/memories/{mid}").status_code, 200)

    def test_analytics_excludes_demo_and_diagnoses_weak_spots(self) -> None:
        self.client.post("/api/v1/analytics", json={"platform": "youtube", "title": "DEMO", "views": 999999, "is_demo": True})
        self.client.post("/api/v1/analytics", json={"platform": "youtube", "category": "mystery", "title": "Real A", "views": 250, "likes": 5, "hook_hold_pct": 35, "avg_watch_pct": 30, "ctr_pct": 2.9, "published_hour_ist": 20})
        self.client.post("/api/v1/analytics", json={"platform": "instagram", "category": "mystery", "title": "Real B", "views": 500, "likes": 12, "hook_hold_pct": 40, "avg_watch_pct": 34, "ctr_pct": 3.5, "published_hour_ist": 20})
        an = self.client.get("/api/v1/analytics").json()["analysis"]
        self.assertEqual(an["total_real_samples"], 2)
        self.assertEqual(an["combined"]["total_views"], 750)
        self.assertIn("Low sample warning", an["confidence_warning"])

    def test_content_intel_and_multi_aspect_video_bundle(self) -> None:
        pkg = self.client.post("/api/v1/content/generate-package", json={"topic": "Secret Himalayan Cave", "duration_sec": 20})
        self.assertEqual(pkg.status_code, 200)
        prod = self.client.post("/api/v1/content/produce", json={"title": "Secret Himalayan Cave Mystery", "hook_0_2s": "Ruko! Ye gufa 500 saal se band thi...", "script": "Ruko! Ye gufa 500 saal se band thi. Andar jo mila wo science bhi nahi samajh paayi. Comment YES!", "aspect_ratio": "9:16", "duration_sec": 12})
        self.assertEqual(prod.status_code, 200)
        item = prod.json()["item"]
        self.assertEqual(item["status"], "ready")
        self.assertEqual(self.client.get(item["video_url"]).status_code, 200)
        self.assertEqual(self.client.get(item["thumbnail_url"]).status_code, 200)
        self.assertEqual(self.client.get(item["subtitle_url"]).status_code, 200)

    def test_publishing_duplicate_guard_and_approval_gate(self) -> None:
        q1 = self.client.post("/api/v1/publishing", json={"platforms": ["youtube", "instagram", "facebook"], "title": "Unique Post #1", "caption": "Test", "dry_run": True}).json()
        self.assertEqual(len(q1["created"]), 3)
        q2 = self.client.post("/api/v1/publishing", json={"platforms": ["youtube", "instagram", "facebook"], "title": "Unique Post #1", "caption": "Test", "dry_run": True}).json()
        self.assertEqual(len(q2["created"]), 0)
        self.assertEqual(len(q2["duplicates_skipped"]), 3)
        item_id = q1["created"][0]["id"]
        self.assertEqual(self.client.post(f"/api/v1/publishing/{item_id}/execute").status_code, 403)
        self.assertEqual(self.client.post(f"/api/v1/publishing/{item_id}/approve").status_code, 200)
        self.assertEqual(self.client.post(f"/api/v1/publishing/{item_id}/execute").json()["item"]["status"], "dry_run_done")

    def test_integrations_marketplace_and_backup_audit(self) -> None:
        add = self.client.post("/api/v1/integrations", json={"name": "Custom Kling MCP", "category": "mcp", "provider_type": "mcp_http", "endpoint_url": "https://example.com/mcp", "api_key": "tok123", "is_preferred": True})
        self.assertEqual(add.status_code, 200)
        pid = add.json()["provider"]["id"]
        self.assertEqual(self.client.delete(f"/api/v1/integrations/{pid}").status_code, 200)
        self.assertTrue(self.client.post("/api/v1/system/backup").json()["ok"])
        self.assertGreater(len(self.client.get("/api/v1/system/audit").json()["logs"]), 0)


if __name__ == "__main__":
    unittest.main()

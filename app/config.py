"""Core configuration for Autonomous AI Social Media Growth OS."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
MEDIA_DIR = DATA_DIR / "media"
BACKUP_DIR = DATA_DIR / "backups"
DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "growth_os_v2.db")))
VAULT_KEY_FILE = DATA_DIR / ".vault_key"

APP_NAME = "Autonomous AI Social Media Growth OS"
APP_SHORT_NAME = "GrowthOS AI"
APP_VERSION = "2.0.0"

ADMIN_PASSCODE = os.getenv("ADMIN_PASSCODE", "").strip()
DEFAULT_DRY_RUN = os.getenv("DEFAULT_DRY_RUN", "true").lower() == "true"
ALLOWED_ORIGINS = [
    o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()
]

YOUTUBE_DAILY_QUOTA_LIMIT = int(os.getenv("YOUTUBE_DAILY_QUOTA_LIMIT", "9500"))
AI_DAILY_CALL_LIMIT = int(os.getenv("AI_DAILY_CALL_LIMIT", "60"))
MAX_JOB_RETRIES = int(os.getenv("MAX_JOB_RETRIES", "3"))

for d in (DATA_DIR, MEDIA_DIR, BACKUP_DIR):
    d.mkdir(parents=True, exist_ok=True)

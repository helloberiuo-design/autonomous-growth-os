"""Security: Fernet encryption vault, masking, hashing, and optional passcode session auth."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app import config
from app.database import connect, utc_now

KNOWN_SECRET_KEYS = [
    "gemini_api_key",
    "openai_api_key",
    "youtube_api_key",
    "youtube_oauth_access_token",
    "youtube_oauth_refresh_token",
    "instagram_access_token",
    "instagram_user_id",
    "facebook_page_access_token",
    "facebook_page_id",
]

_ACTIVE_SESSIONS: set[str] = set()


def _fernet() -> Fernet:
    env_key = os.getenv("VAULT_MASTER_KEY", "").strip()
    if env_key:
        return Fernet(env_key.encode("utf-8"))
    kf = config.VAULT_KEY_FILE
    kf.parent.mkdir(parents=True, exist_ok=True)
    if kf.exists():
        raw = kf.read_bytes().strip()
        if raw:
            return Fernet(raw)
    new_key = Fernet.generate_key()
    kf.write_bytes(new_key)
    try:
        os.chmod(kf, 0o600)
    except OSError:
        pass
    return Fernet(new_key)


def encrypt_text(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_text(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 6:
        return "*" * len(value)
    return f"{value[:3]}...{value[-4:]}"


def content_fingerprint(*parts: str) -> str:
    joined = "|".join((p or "").strip().lower() for p in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:24]


def set_secret(key: str, value: str, db_path: Path | None = None) -> None:
    clean = (value or "").strip()
    with connect(db_path) as conn:
        if not clean:
            conn.execute("DELETE FROM secrets WHERE key = ?", (key,))
            return
        conn.execute(
            """
            INSERT INTO secrets (key, encrypted_value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET encrypted_value = excluded.encrypted_value, updated_at = excluded.updated_at
            """,
            (key, encrypt_text(clean), utc_now()),
        )


def get_secret(key: str, db_path: Path | None = None) -> str:
    with connect(db_path) as conn:
        row = conn.execute("SELECT encrypted_value FROM secrets WHERE key = ?", (key,)).fetchone()
    return decrypt_text(row["encrypted_value"]) if row else ""


def list_masked_secrets(db_path: Path | None = None) -> dict[str, dict[str, object]]:
    with connect(db_path) as conn:
        rows = conn.execute("SELECT key, encrypted_value, updated_at FROM secrets").fetchall()
    stored = {r["key"]: r for r in rows}
    out: dict[str, dict[str, object]] = {}
    for k in sorted(set(KNOWN_SECRET_KEYS) | set(stored.keys())):
        if k in stored:
            plain = decrypt_text(stored[k]["encrypted_value"])
            out[k] = {
                "configured": bool(plain),
                "masked": mask_secret(plain),
                "updated_at": stored[k]["updated_at"],
            }
        else:
            out[k] = {"configured": False, "masked": "", "updated_at": ""}
    return out


def verify_admin_passcode(passcode: str) -> str | None:
    if not config.ADMIN_PASSCODE:
        return None
    if hmac.compare_digest(passcode.strip(), config.ADMIN_PASSCODE):
        tok = secrets.token_urlsafe(32)
        _ACTIVE_SESSIONS.add(tok)
        return tok
    return None


def is_valid_session(token: str) -> bool:
    if not config.ADMIN_PASSCODE:
        return True
    return token in _ACTIVE_SESSIONS

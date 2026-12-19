"""Password hashing and opaque, database-backed session authentication."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
from typing import Annotated, Any
from uuid import uuid4
from fastapi import Cookie, HTTPException, status
from app.database.client import database_connection
from app.schemas.auth import AuthUser

SESSION_COOKIE_NAME = "caretai_session"
SESSION_LIFETIME_SECONDS = 14 * 24 * 60 * 60
PASSWORD_HASH_ITERATIONS = 600_000

def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")

def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_HASH_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_HASH_ITERATIONS}${_encode(salt)}${_encode(digest)}"

def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, rounds, salt, expected = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256": return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), _decode(salt), int(rounds))
        return hmac.compare_digest(actual, _decode(expected))
    except (ValueError, TypeError): return False

def create_session(connection: Any, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    connection.execute("INSERT INTO auth_sessions VALUES (?, ?, ?, ?, ?)", (
        str(uuid4()), user_id, hashlib.sha256(token.encode()).hexdigest(),
        now.isoformat(timespec="seconds"),
        (now + timedelta(seconds=SESSION_LIFETIME_SECONDS)).isoformat(timespec="seconds")))
    return token

def session_cookie_settings() -> dict[str, Any]:
    return {"httponly": True, "secure": os.getenv("CARETAI_COOKIE_SECURE", "false").strip().casefold() in {"1", "true", "yes"},
            "samesite": "lax", "path": "/", "max_age": SESSION_LIFETIME_SECONDS}

def revoke_session(token: str | None) -> None:
    if token:
        with database_connection() as db:
            db.execute("DELETE FROM auth_sessions WHERE token_hash=?", (hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest(),))

def current_user(raw_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None) -> AuthUser:
    if not raw_token:
        raise HTTPException(status_code=401, detail="Sign in to continue")
    token_hash = hashlib.sha256(raw_token.encode("ascii", errors="ignore")).hexdigest()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with database_connection() as db:
        row = db.execute("""SELECT u.id, u.full_name, u.email,
            CASE WHEN EXISTS (SELECT 1 FROM admin_grants a WHERE a.user_id=u.id) THEN 'admin' ELSE u.role END AS role,
            u.date_of_birth, u.patient_name, u.patient_date_of_birth, u.caregiver_relationship
            FROM auth_sessions s JOIN users u ON u.id=s.user_id
            WHERE s.token_hash=? AND s.expires_at>? AND u.is_active=1""", (token_hash, now)).fetchone()
        if row is None:
            db.execute("DELETE FROM auth_sessions WHERE token_hash=? AND expires_at<=?", (token_hash, now))
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Your session has expired. Please sign in again.")
    return AuthUser(**dict(row))

"""Password hashing and opaque, database-backed session authentication."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
from typing import Annotated, Any
from uuid import uuid4

from app.schemas.auth import AuthUser

from fastapi import Cookie, HTTPException, status

from app.database.client import database_connection


SESSION_COOKIE_NAME = "caretai_session"
SESSION_LIFETIME_SECONDS = 14 * 24 * 60 * 60
PASSWORD_HASH_ITERATIONS = 600_000


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_HASH_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_HASH_ITERATIONS}${_encode(salt)}${_encode(digest)}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, rounds, salt, expected = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), _decode(salt), int(rounds))
        return hmac.compare_digest(actual, _decode(expected))
    except (ValueError, TypeError):
        return False


def create_session(connection: Any, user_id: str) -> str:
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("ascii")).hexdigest()
    now = datetime.now(timezone.utc)
    connection.execute(
        "INSERT INTO auth_sessions (id, user_id, token_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
        (
            str(uuid4()),
            user_id,
            token_hash,
            now.isoformat(timespec="seconds"),
            (now + timedelta(seconds=SESSION_LIFETIME_SECONDS)).isoformat(timespec="seconds"),
        ),
    )
    return raw_token


def session_cookie_settings() -> dict[str, Any]:
    return {
        "httponly": True,
        "secure": os.getenv("CARETAI_COOKIE_SECURE", "false").strip().casefold() in {"1", "true", "yes"},
        "samesite": "lax",
        "path": "/",
        "max_age": SESSION_LIFETIME_SECONDS,
    }


def revoke_session(raw_token: str | None) -> None:
    if not raw_token:
        return
    token_hash = hashlib.sha256(raw_token.encode("ascii", errors="ignore")).hexdigest()
    with database_connection() as connection:
        connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))


def current_user(raw_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None) -> AuthUser:
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in to continue")

    token_hash = hashlib.sha256(raw_token.encode("ascii", errors="ignore")).hexdigest()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with database_connection() as connection:
        row = connection.execute(
            """SELECT u.id, u.full_name, u.email, u.role, u.date_of_birth,
                      u.patient_name, u.patient_date_of_birth, u.caregiver_relationship, u.specialty
               FROM auth_sessions s JOIN users u ON u.id = s.user_id
               WHERE s.token_hash = ? AND s.expires_at > ?""",
            (token_hash, now),
        ).fetchone()
        if row is None:
            connection.execute("DELETE FROM auth_sessions WHERE token_hash = ? AND expires_at <= ?", (token_hash, now))

    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Your session has expired. Please sign in again.")
    return AuthUser(**{key: row[key] for key in (
        "id", "full_name", "email", "role", "date_of_birth", "patient_name",
        "patient_date_of_birth", "caregiver_relationship", "specialty",
    )})

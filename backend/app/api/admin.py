"""Local administrator API. Grants are provisioned offline, never by registration."""
import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.core.auth import current_user, hash_password
from app.database.client import database_connection
from app.schemas.auth import AuthRegistration, AuthUser, EMAIL_PATTERN


def require_admin(user: Annotated[AuthUser, Depends(current_user)]) -> AuthUser:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user

def check_origin(request: Request):
    origin = request.headers.get("origin")
    allowed = {s.strip() for s in os.getenv("CARETAI_FRONTEND_ORIGINS", "http://localhost:8443,http://127.0.0.1:8443").split(",")}
    if origin and origin not in allowed:
        raise HTTPException(status_code=403, detail="Origin not allowed")
    if request.method in {"POST", "PATCH"} and request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="JSON required")

router = APIRouter(prefix="/admin", tags=["administration"], dependencies=[Depends(require_admin), Depends(check_origin)])
Admin = Annotated[AuthUser, Depends(require_admin)]

class AccountCreate(AuthRegistration):
    model_config = ConfigDict(extra="forbid")

class AccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    email: str | None = Field(default=None, min_length=3, max_length=320)
    is_active: bool | None = None

    @field_validator("full_name")
    @classmethod
    def name_valid(cls, value):
        if value is None: return value
        value = " ".join(value.split())
        if not value: raise ValueError("Enter a name")
        return value

    @field_validator("email")
    @classmethod
    def email_valid(cls, value):
        if value is None: return value
        value = value.strip().casefold()
        if not EMAIL_PATTERN.fullmatch(value): raise ValueError("Enter a valid email address")
        return value

def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")

def audit(db, actor, action, target, fields):
    db.execute("INSERT INTO admin_audit_log VALUES (?, ?, ?, ?, ?, ?)",
        (str(uuid4()), actor, action, target, json.dumps({"fields": fields}), now()))

@router.get("/dashboard")
def dashboard():
    with database_connection() as db:
        rows = db.execute("""SELECT role, COUNT(*) AS count FROM users u WHERE NOT EXISTS
            (SELECT 1 FROM admin_grants a WHERE a.user_id=u.id) GROUP BY role""").fetchall()
        active = db.execute("""SELECT COUNT(*) FROM users u WHERE is_active=1 AND NOT EXISTS
            (SELECT 1 FROM admin_grants a WHERE a.user_id=u.id)""").fetchone()[0]
        logs = db.execute("SELECT COUNT(*) FROM admin_audit_log").fetchone()[0]
    counts = {r["role"]: r["count"] for r in rows}
    return {"doctors": counts.get("doctor", 0), "patients": counts.get("patient", 0),
            "caregivers": counts.get("caregiver", 0), "active": active, "audit_events": logs}

@router.get("/accounts")
def accounts(role: Literal["doctor", "patient", "caregiver"] | None = None):
    with database_connection() as db:
        rows = db.execute("""SELECT id, full_name, email, role, is_active, created_at FROM users u
            WHERE NOT EXISTS (SELECT 1 FROM admin_grants a WHERE a.user_id=u.id)
            AND (? IS NULL OR role=?) ORDER BY created_at DESC, id""", (role, role)).fetchall()
        return [dict(row) for row in rows]

@router.post("/accounts", status_code=201)
def create_account(payload: AccountCreate, admin: Admin):
    user_id = str(uuid4())
    try:
        with database_connection() as db:
            db.execute("""INSERT INTO users (id, full_name, email, password_hash, role, date_of_birth,
                patient_name, patient_date_of_birth, caregiver_relationship, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
                user_id, payload.full_name, payload.email, hash_password(payload.password), payload.role,
                payload.date_of_birth.isoformat() if payload.date_of_birth else None, payload.patient_name,
                payload.patient_date_of_birth.isoformat() if payload.patient_date_of_birth else None,
                payload.caregiver_relationship, now()))
            audit(db, admin.id, "account.created", user_id, ["full_name", "email", "role"])
    except sqlite3.IntegrityError as exc:
        if getattr(exc, "sqlite_errorname", "") == "SQLITE_CONSTRAINT_UNIQUE":
            raise HTTPException(status_code=409, detail="Email already in use") from exc
        raise HTTPException(status_code=500, detail="Account could not be created") from exc
    return {"id": user_id}

@router.patch("/accounts/{user_id}")
def update_account(user_id: str, payload: AccountUpdate, admin: Admin):
    updates = payload.model_dump(exclude_unset=True)
    if not updates or any(value is None for value in updates.values()):
        raise HTTPException(status_code=422, detail="Provide account fields to update")
    try:
        with database_connection() as db:
            row = db.execute("""SELECT id, full_name, email, is_active FROM users u WHERE id=?
                AND NOT EXISTS (SELECT 1 FROM admin_grants a WHERE a.user_id=u.id)""", (user_id,)).fetchone()
            if row is None: raise HTTPException(status_code=404, detail="Account not found")
            changed = {key: value for key, value in updates.items() if row[key] != value}
            if changed:
                db.execute("UPDATE users SET " + ", ".join(f"{key} = ?" for key in changed) + " WHERE id = ?", (*changed.values(), user_id))
                if changed.get("is_active") is False:
                    db.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))
                audit(db, admin.id, "account.updated", user_id, sorted(changed))
    except sqlite3.IntegrityError as exc:
        if getattr(exc, "sqlite_errorname", "") == "SQLITE_CONSTRAINT_UNIQUE":
            raise HTTPException(status_code=409, detail="Email already in use") from exc
        raise HTTPException(status_code=500, detail="Account could not be updated") from exc
    return {"id": user_id, "changed": sorted(changed)}

@router.get("/audit-logs")
def audit_logs(admin: Admin):
    with database_connection() as db:
        rows = db.execute("""SELECT l.id, l.created_at, l.action, l.actor_id, l.target_id, l.details,
            u.full_name AS actor_name FROM admin_audit_log l JOIN users u ON u.id=l.actor_id
            ORDER BY l.created_at DESC, l.rowid DESC LIMIT 200""").fetchall()
        return [{**dict(row), "details": json.loads(row["details"])} for row in rows]

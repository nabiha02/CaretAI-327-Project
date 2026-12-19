"""Account-scoped care plans and patient-uploaded records for the local demo."""
import json
import os
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from app.core.auth import current_user
from app.database.client import database_connection
from app.schemas.auth import AuthUser

router = APIRouter(prefix="/api", tags=["care plan and records"])
User = Annotated[AuthUser, Depends(current_user)]
MAX_BYTES = 10 * 1024 * 1024


def init_tables(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS patient_care_plans (
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id TEXT NOT NULL REFERENCES users(id),
        plan_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS patient_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id TEXT NOT NULL REFERENCES users(id),
        kind TEXT NOT NULL, filename TEXT NOT NULL, content_type TEXT NOT NULL,
        size_bytes INTEGER NOT NULL, data BLOB NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")


def patient_only(user: AuthUser):
    if user.role not in ("patient", "caregiver"):
        raise HTTPException(403, "Patient or caregiver account required")


@router.get("/care-plan")
def get_care_plan(user: User):
    patient_only(user)
    with database_connection() as conn:
        init_tables(conn)
        row = conn.execute("SELECT id, plan_json, created_at FROM patient_care_plans WHERE owner_id = ? ORDER BY id DESC LIMIT 1", (user.id,)).fetchone()
    if not row:
        raise HTTPException(404, "No care plan has been shared yet.")
    plan = json.loads(row["plan_json"])
    plan.update(id=row["id"], updated_at=row["created_at"] + "Z")
    return plan


def sniff(data: bytes):
    if data.startswith(b"%PDF"): return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"): return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"): return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP": return "image/webp"
    return None


@router.post("/uploads", status_code=201)
def upload(user: User, kind: Annotated[Literal["prescription", "test_report"], Form()], file: Annotated[UploadFile, File()]):
    patient_only(user)
    data = file.file.read(MAX_BYTES + 1)
    if not data: raise HTTPException(400, "The file is empty.")
    if len(data) > MAX_BYTES: raise HTTPException(413, "The file is larger than 10 MB.")
    content_type = sniff(data)
    if not content_type: raise HTTPException(400, "Only PDF, JPG, PNG or WEBP files are allowed.")
    filename = os.path.basename((file.filename or "upload").replace("\\", "/"))[:200] or "upload"
    with database_connection() as conn:
        init_tables(conn)
        result = conn.execute("INSERT INTO patient_records (owner_id, kind, filename, content_type, size_bytes, data) VALUES (?, ?, ?, ?, ?, ?)", (user.id, kind, filename, content_type, len(data), data))
        return {"id": result.lastrowid}


@router.get("/uploads")
def list_uploads(user: User):
    patient_only(user)
    with database_connection() as conn:
        init_tables(conn)
        rows = conn.execute("SELECT id, kind, filename, content_type, size_bytes, created_at FROM patient_records WHERE owner_id = ? ORDER BY id DESC", (user.id,)).fetchall()
    return [{**dict(row), "created_at": row["created_at"] + "Z"} for row in rows]


@router.get("/uploads/{upload_id}/file")
def download(upload_id: int, user: User, inline: bool = False):
    patient_only(user)
    with database_connection() as conn:
        init_tables(conn)
        row = conn.execute("SELECT filename, content_type, data FROM patient_records WHERE id = ? AND owner_id = ?", (upload_id, user.id)).fetchone()
    if row is None: raise HTTPException(404, "File not found")
    disposition = "inline" if inline else "attachment"
    return Response(content=row["data"], media_type=row["content_type"], headers={"Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row['filename'])}", "X-Content-Type-Options": "nosniff"})


@router.delete("/uploads/{upload_id}", status_code=204)
def remove(upload_id: int, user: User):
    patient_only(user)
    with database_connection() as conn:
        init_tables(conn)
        result = conn.execute("DELETE FROM patient_records WHERE id = ? AND owner_id = ?", (upload_id, user.id))
        if not result.rowcount: raise HTTPException(404, "File not found")

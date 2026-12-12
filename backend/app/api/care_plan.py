"""Account-scoped care plans and private patient-uploaded records."""
import json
import os
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from app.core.auth import current_user
from app.database.client import database_connection
from app.schemas.auth import AuthUser

CurrentUser = Annotated[AuthUser, Depends(current_user)]
router = APIRouter(prefix="/api", tags=["care plan and records"])
MAX_BYTES = 10 * 1024 * 1024


def patient_account(user: CurrentUser) -> str:
    # Caregiver accounts currently own their own separate records. A shared
    # patient relationship is not implemented, so names never grant access.
    if user.role not in ("patient", "caregiver"):
        raise HTTPException(403, "A patient or caregiver account is required.")
    return user.id


def check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    allowed = {s.strip() for s in os.getenv(
        "CARETAI_FRONTEND_ORIGINS", "http://localhost:8443,http://127.0.0.1:8443"
    ).split(",") if s.strip()}
    if origin and origin not in allowed:
        raise HTTPException(403, "Origin not permitted.")


def sniff(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.get("/care-plan")
def get_care_plan(user: CurrentUser):
    owner_id = patient_account(user)
    with database_connection() as connection:
        row = connection.execute(
            "SELECT plan_json FROM patient_care_plans WHERE owner_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            (owner_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "No care plan has been shared yet.")
    return json.loads(row["plan_json"])


@router.get("/uploads")
def list_uploads(user: CurrentUser):
    owner_id = patient_account(user)
    with database_connection() as connection:
        rows = connection.execute(
            "SELECT id, kind, filename, content_type, size_bytes, created_at FROM patient_uploads WHERE owner_id = ? ORDER BY created_at DESC, id DESC",
            (owner_id,),
        ).fetchall()
    return [dict(row) for row in rows]


@router.post("/uploads", status_code=201)
async def upload(request: Request, user: CurrentUser, file: UploadFile = File(...),
                 kind: Literal["prescription", "test_report"] = Form("test_report")):
    check_origin(request)
    owner_id = patient_account(user)
    data = await file.read(MAX_BYTES + 1)
    await file.close()
    if not data:
        raise HTTPException(400, "The file is empty.")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The file is larger than 10 MB.")
    content_type = sniff(data)
    if content_type is None:
        raise HTTPException(400, "Only PDF, JPG, PNG or WEBP files are allowed.")
    filename = os.path.basename((file.filename or "upload").replace("\\", "/"))[:200]
    filename = "".join(c for c in filename if c.isprintable()).strip() or "upload"
    upload_id = str(uuid4())
    created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with database_connection() as connection:
        connection.execute(
            "INSERT INTO patient_uploads (id, owner_id, kind, filename, content_type, size_bytes, data, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (upload_id, owner_id, kind, filename, content_type, len(data), data, created_at),
        )
    return {"id": upload_id, "created_at": created_at}


@router.get("/uploads/{upload_id}/file")
def download(upload_id: str, user: CurrentUser, inline: bool = False):
    owner_id = patient_account(user)
    with database_connection() as connection:
        row = connection.execute(
            "SELECT filename, content_type, data FROM patient_uploads WHERE id = ? AND owner_id = ?",
            (upload_id, owner_id),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "File not found.")
    # PDFs are downloaded, not rendered inline; images can display as thumbnails.
    disposition = "inline" if inline and row["content_type"].startswith("image/") else "attachment"
    return Response(content=bytes(row["data"]), media_type=row["content_type"], headers={
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row['filename'], safe='')}",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox; default-src 'none'",
        "Cache-Control": "private, no-store",
    })


@router.delete("/uploads/{upload_id}", status_code=204)
def remove(upload_id: str, request: Request, user: CurrentUser):
    check_origin(request)
    owner_id = patient_account(user)
    with database_connection() as connection:
        result = connection.execute("DELETE FROM patient_uploads WHERE id = ? AND owner_id = ?", (upload_id, owner_id))
        if result.rowcount == 0:
            raise HTTPException(404, "File not found.")

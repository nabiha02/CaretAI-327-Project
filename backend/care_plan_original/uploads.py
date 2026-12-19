"""Patient records: old prescriptions and test reports (PDF or photo)."""
import os
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response

from db import pool

router = APIRouter(prefix="/api/uploads", tags=["uploads"])
MAX_BYTES = 10 * 1024 * 1024


def sniff(data: bytes) -> str | None:
    """Detect the real file type from its first bytes instead of trusting the client."""
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.post("", status_code=201)
def upload(
    patient: str = Form(..., min_length=1, max_length=120),
    kind: Literal["prescription", "test_report"] = Form("prescription"),
    file: UploadFile = File(...),
):
    data = file.file.read(MAX_BYTES + 1)
    if not data:
        raise HTTPException(400, "The file is empty.")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The file is larger than 10 MB.")
    content_type = sniff(data)
    if content_type is None:
        raise HTTPException(400, "Only PDF, JPG, PNG or WEBP files are allowed.")
    filename = os.path.basename((file.filename or "upload").replace("\\", "/"))[:200] or "upload"
    with pool.connection() as conn:
        row = conn.execute(
            """INSERT INTO patient_uploads (patient_name, kind, filename, content_type, size_bytes, data)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id, created_at""",
            (patient.strip(), kind, filename, content_type, len(data), data),
        ).fetchone()
    return {"id": row["id"], "created_at": row["created_at"].isoformat()}


@router.get("")
def list_uploads(patient: str = Query(..., min_length=1, max_length=120)):
    with pool.connection() as conn:
        rows = conn.execute(
            """SELECT id, kind, filename, content_type, size_bytes, created_at
               FROM patient_uploads WHERE lower(patient_name) = lower(%s)
               ORDER BY id DESC""",
            (patient.strip(),),
        ).fetchall()
    return [{**r, "created_at": r["created_at"].isoformat()} for r in rows]


@router.get("/{upload_id}/file")
def download(upload_id: int, inline: bool = False):
    with pool.connection() as conn:
        row = conn.execute(
            "SELECT filename, content_type, data FROM patient_uploads WHERE id = %s",
            (upload_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "File not found")
    disposition = "inline" if inline else "attachment"
    return Response(
        content=bytes(row["data"]),
        media_type=row["content_type"],
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row['filename'])}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{upload_id}", status_code=204)
def remove(upload_id: int):
    with pool.connection() as conn:
        cur = conn.execute("DELETE FROM patient_uploads WHERE id = %s", (upload_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "File not found")

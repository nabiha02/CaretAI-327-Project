"""Visit-scoped doctor workspace and patient responses with assignment checks."""

import json
from pathlib import PurePath
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.auth import current_user
from app.database.client import database_connection
from app.pipeline.clinical_facts import extract_clinical_facts
from app.schemas.auth import AuthUser
from app.services.storage import _canonical_id_column, get_visit, list_messages, utc_now

router = APIRouter(prefix="/doctor", tags=["doctor workspace"])
CurrentUser = Annotated[AuthUser, Depends(current_user)]


class DoctorVisitSummary(BaseModel):
    id: str
    date: str
    status: str
    recorded_at: str
    mode: str
    main_concern: str
    summary: str
    confirmed_summary: dict | None
    report_summary: str | None
    submitted_at: str | None
    review_status: str
    patient_attachment_count: int = 0
    patient_response_count: int = 0


class DoctorPatientSummary(BaseModel):
    id: str
    name: str | None
    latest_visit: DoctorVisitSummary | None
    pending_reviews: int
    visits: list[DoctorVisitSummary]


@router.get("/patients", response_model=list[DoctorPatientSummary])
def list_assigned_patients(user: CurrentUser):
    """Return legacy owner assignments and explicitly selected visit assignments.

    A new visit-level assignment never shares the owner's other visits.
    In-progress visits are not shared here. This route cannot grant access.
    """
    if user.role != "doctor":
        raise HTTPException(status_code=403, detail="Doctor access required")
    try:
        with database_connection() as connection:
            _ensure_care_tables(connection)
            visit_id_column = _canonical_id_column(connection, "visits")
            rows = connection.execute(
                f"""SELECT u.id AS owner_id, u.role, u.full_name, u.patient_name,
                          v."{visit_id_column}" AS visit_id, v.date, v.status, v.review,
                          v.created_at, v.mode, v."mainConcern", v.summary,
                          (SELECT COUNT(*) FROM visit_care_requests cr JOIN visit_request_attachments a ON a.request_id=cr.id WHERE cr.visit_id=v.id AND a.uploaded_by=v.owner_id) AS patient_attachment_count,
                          (SELECT COUNT(*) FROM visit_care_requests cr WHERE cr.visit_id=v.id AND cr.response IS NOT NULL AND trim(cr.response) <> '') AS patient_response_count,
                          (SELECT va.assigned_at FROM visit_doctor_assignments va WHERE va.visit_id=v.id AND va.doctor_id=d.id) AS assigned_at,
                          (SELECT r.summary FROM reports r
                           WHERE r.visit_id = v.id AND r.status = 'Draft'
                           ORDER BY r.updated_at DESC, r.rowid DESC LIMIT 1) AS report_summary
                   FROM users d
                   JOIN users u ON u.role IN ('patient', 'caregiver')
                   LEFT JOIN visits v ON v.owner_id = u.id AND v.status IN ('Confirmed', 'Reviewed')
                       AND ((EXISTS (SELECT 1 FROM doctor_patient_assignments a WHERE a.doctor_id=d.id AND a.patient_owner_id=u.id)
                             AND NOT EXISTS (SELECT 1 FROM visit_doctor_assignments va0 WHERE va0.visit_id=v.id))
                            OR EXISTS (SELECT 1 FROM visit_doctor_assignments va WHERE va.doctor_id=d.id AND va.visit_id=v.id))
                   WHERE d.id = ? AND d.role='doctor'
                     AND (EXISTS (SELECT 1 FROM doctor_patient_assignments a WHERE a.doctor_id=d.id AND a.patient_owner_id=u.id)
                          OR EXISTS (SELECT 1 FROM visit_doctor_assignments va JOIN visits av ON av.id=va.visit_id WHERE va.doctor_id=d.id AND av.owner_id=u.id))
                   ORDER BY lower(u.full_name), u.id, v.created_at DESC, v.rowid DESC""",
                (user.id,),
            ).fetchall()
            patients: dict[str, dict] = {}
            for row in rows:
                owner_id = row["owner_id"]
                if owner_id not in patients:
                    name = row["patient_name"] if row["role"] == "caregiver" else row["full_name"]
                    patients[owner_id] = {"id": owner_id, "name": name or None, "latest_visit": None, "pending_reviews": 0, "visits": []}
                patient = patients[owner_id]
                if row["visit_id"] is None:
                    continue
                try:
                    review = json.loads(row["review"])
                except (TypeError, ValueError):
                    continue
                # A status alone is not proof that the patient submitted the visit.
                # Fail closed for legacy, malformed, or explicitly unconfirmed records.
                if not isinstance(review, dict) or review.get("patientConfirmed") is not True or review.get("status") not in ("Waiting for doctor review", "Reviewed"):
                    continue
                submitted_at = row["assigned_at"] or review.get("patientConfirmedAt")
                confirmed_summary = None
                corrections = review.get("patientCorrections")
                if isinstance(corrections, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in corrections.items()):
                    saved_visit = get_visit(connection, row["visit_id"], owner_id=owner_id)
                    messages = list_messages(connection, row["visit_id"], owner_id=owner_id)
                    if saved_visit and (row["summary"].strip() or any(value.strip() for value in corrections.values())):
                        facts = extract_clinical_facts(saved_visit, messages)["facts"]
                        confirmed_summary = {
                            "facts": [{"label": f["label"], "value": f["value"], "status": f["status"], "category": f["category"]} for f in facts],
                            "reviewed_fields": corrections,
                        }
                visit = {"id": str(row["visit_id"]), "date": row["date"], "status": row["status"], "recorded_at": row["created_at"], "mode": row["mode"], "main_concern": row["mainConcern"], "summary": row["summary"], "confirmed_summary": confirmed_summary, "report_summary": row["report_summary"], "submitted_at": submitted_at if isinstance(submitted_at, str) else None, "review_status": review["status"], "patient_attachment_count": row["patient_attachment_count"], "patient_response_count": row["patient_response_count"]}
                patient["visits"].append(visit)
                if patient["latest_visit"] is None:
                    patient["latest_visit"] = visit
                if row["status"] == "Confirmed" and review["status"] == "Waiting for doctor review":
                    patient["pending_reviews"] += 1
            return list(patients.values())
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not load assigned patients") from exc


class MedicationRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    instructions: str = Field(max_length=2000)
    dose_size: str = Field(default="", max_length=24, pattern=r"^(?:|(?:0|[1-9][0-9]*)(?:\.[0-9]+)?)$")
    dose_unit: str = Field(default="", max_length=40)
    morning: str = Field(default="", max_length=24, pattern=r"^(?:|(?:0|[1-9][0-9]*)(?:\.[0-9]+)?)$")
    noon: str = Field(default="", max_length=24, pattern=r"^(?:|(?:0|[1-9][0-9]*)(?:\.[0-9]+)?)$")
    night: str = Field(default="", max_length=24, pattern=r"^(?:|(?:0|[1-9][0-9]*)(?:\.[0-9]+)?)$")

    @model_validator(mode="after")
    def validate_dose_and_schedule(self):
        if bool(self.dose_size) != bool(self.dose_unit):
            raise ValueError("Enter both dose size and unit, or leave both blank")
        if self.dose_size and Decimal(self.dose_size) <= 0:
            raise ValueError("Dose size must be greater than zero")
        if any((self.morning, self.noon, self.night)) and not all((self.morning, self.noon, self.night)):
            raise ValueError("Enter all three timing quantities, using 0 when none, or leave all blank")
        return self


class CarePlanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: int = Field(ge=0)
    instructions: str = Field(max_length=5000)
    diet: str = Field(max_length=5000)
    medications: list[MedicationRecommendation] = Field(max_length=50)


class CareRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["test", "report", "comment"]
    title: str = Field(min_length=1, max_length=200)
    instructions: str = Field(min_length=1, max_length=5000)


class CareRequestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    response: str = Field(min_length=1, max_length=10000)


def _authorized_visit(connection, visit_id: UUID, user: AuthUser, *, doctor_only: bool = False):
    """Match the same visit-level/legacy assignment and confirmation rules as the directory."""
    if doctor_only and user.role != "doctor":
        raise HTTPException(status_code=403, detail="Doctor access required")
    id_column = _canonical_id_column(connection, "visits")
    row = connection.execute(f'SELECT id, owner_id, status, review FROM visits WHERE "{id_column}"=?', (str(visit_id),)).fetchone()
    if row is None or row["status"] not in ("Confirmed", "Reviewed"):
        raise HTTPException(status_code=404, detail="Visit unavailable")
    try:
        review = json.loads(row["review"])
    except (TypeError, ValueError):
        review = None
    if not isinstance(review, dict) or review.get("patientConfirmed") is not True or review.get("status") not in ("Waiting for doctor review", "Reviewed"):
        raise HTTPException(status_code=404, detail="Visit unavailable")
    if user.role == "doctor":
        allowed = connection.execute("""SELECT 1 WHERE
            EXISTS (SELECT 1 FROM visit_doctor_assignments WHERE visit_id=? AND doctor_id=?)
            OR (NOT EXISTS (SELECT 1 FROM visit_doctor_assignments WHERE visit_id=?)
                AND EXISTS (SELECT 1 FROM doctor_patient_assignments WHERE doctor_id=? AND patient_owner_id=?))""",
            (row["id"], user.id, row["id"], user.id, row["owner_id"])).fetchone()
    else:
        allowed = user.role in ("patient", "caregiver") and row["owner_id"] == user.id
    if not allowed:
        raise HTTPException(status_code=404, detail="Visit unavailable")
    return row


def _ensure_care_tables(connection):
    # The dedicated Postgres schema is installed explicitly, never during requests.
    if getattr(connection, "is_postgres", False):
        return
    # Additive tables are initialized only when a care workspace is used.
    connection.execute("""CREATE TABLE IF NOT EXISTS visit_care_plans (
        visit_id PRIMARY KEY REFERENCES visits(id) ON DELETE RESTRICT,
        instructions TEXT NOT NULL, diet TEXT NOT NULL, medications TEXT NOT NULL,
        revision INTEGER NOT NULL, updated_by TEXT NOT NULL REFERENCES users(id), updated_at TEXT NOT NULL)""")
    connection.execute("""CREATE TABLE IF NOT EXISTS visit_care_requests (
        id TEXT PRIMARY KEY, visit_id NOT NULL REFERENCES visits(id) ON DELETE RESTRICT,
        doctor_id TEXT NOT NULL REFERENCES users(id), kind TEXT NOT NULL CHECK(kind IN ('test','report','comment')),
        title TEXT NOT NULL, instructions TEXT NOT NULL, created_at TEXT NOT NULL,
        response TEXT, responded_at TEXT)""")
    connection.execute("CREATE INDEX IF NOT EXISTS visit_care_requests_visit_idx ON visit_care_requests(visit_id, created_at)")
    connection.execute("""CREATE TABLE IF NOT EXISTS visit_request_attachments (
        id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES visit_care_requests(id) ON DELETE RESTRICT,
        filename TEXT NOT NULL, content_type TEXT NOT NULL, content BLOB NOT NULL,
        uploaded_by TEXT NOT NULL REFERENCES users(id), created_at TEXT NOT NULL)""")
    connection.execute("CREATE INDEX IF NOT EXISTS visit_request_attachments_request_idx ON visit_request_attachments(request_id)")


def _care_data(connection, storage_id):
    plan_row = connection.execute("""SELECT p.instructions, p.diet, p.medications, p.revision, p.updated_at,
        u.full_name AS updated_by FROM visit_care_plans p JOIN users u ON u.id=p.updated_by WHERE p.visit_id=?""", (storage_id,)).fetchone()
    plan = None if plan_row is None else {**dict(plan_row), "medications": json.loads(plan_row["medications"])}
    requests = [dict(row) for row in connection.execute("""SELECT r.id, r.kind, r.title, r.instructions,
        r.created_at, r.response, r.responded_at, u.full_name AS doctor_name
        FROM visit_care_requests r JOIN users u ON u.id=r.doctor_id WHERE r.visit_id=?
        ORDER BY r.created_at DESC, r.rowid DESC""", (storage_id,)).fetchall()]
    attachments = connection.execute("""SELECT a.id, a.request_id, a.filename, a.content_type,
        length(a.content) AS size, a.created_at FROM visit_request_attachments a
        JOIN visit_care_requests r ON r.id=a.request_id WHERE r.visit_id=? ORDER BY a.created_at, a.rowid""", (storage_id,)).fetchall()
    by_request = {item["id"]: item for item in requests}
    for item in requests:
        item["attachments"] = []
    for attachment in attachments:
        data = dict(attachment)
        by_request[data.pop("request_id")]["attachments"].append(data)
    return {"plan": plan, "requests": requests}


@router.get("/visits/{visit_id}/conversation")
def doctor_visit_conversation(visit_id: UUID, user: CurrentUser):
    with database_connection() as connection:
        connection.execute("BEGIN")
        row = _authorized_visit(connection, visit_id, user, doctor_only=True)
        return {"messages": list_messages(connection, visit_id, owner_id=row["owner_id"])}


@router.post("/visits/{visit_id}/review")
def complete_visit_review(visit_id: UUID, user: CurrentUser):
    """Record the assigned doctor's completed review without closing patient requests."""
    with database_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _authorized_visit(connection, visit_id, user, doctor_only=True)
        review = json.loads(row["review"])
        if row["status"] == "Reviewed" and review["status"] == "Reviewed":
            return {"status": "Reviewed", "review": review}
        if row["status"] != "Confirmed" or review["status"] != "Waiting for doctor review":
            raise HTTPException(status_code=409, detail="Visit review status is inconsistent; reload the visit")
        review.update({"status": "Reviewed", "doctor": user.full_name, "date": utc_now(), "doctorId": user.id})
        connection.execute("UPDATE visits SET status=?, review=? WHERE id=?", ("Reviewed", json.dumps(review, ensure_ascii=False), row["id"]))
        return {"status": "Reviewed", "review": review}


@router.get("/visits/{visit_id}/care")
def visit_care(visit_id: UUID, user: CurrentUser):
    with database_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _authorized_visit(connection, visit_id, user)
        _ensure_care_tables(connection)
        return _care_data(connection, row["id"])


@router.put("/visits/{visit_id}/care")
def save_visit_care(visit_id: UUID, update: CarePlanUpdate, user: CurrentUser):
    with database_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _authorized_visit(connection, visit_id, user, doctor_only=True)
        _ensure_care_tables(connection)
        current = connection.execute("SELECT revision FROM visit_care_plans WHERE visit_id=?", (row["id"],)).fetchone()
        revision = current["revision"] if current else 0
        if update.revision != revision:
            raise HTTPException(status_code=409, detail="Care plan changed. Reload it before saving your edits.")
        connection.execute("""INSERT INTO visit_care_plans (visit_id, instructions, diet, medications, revision, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(visit_id) DO UPDATE SET instructions=excluded.instructions,
            diet=excluded.diet, medications=excluded.medications, revision=excluded.revision,
            updated_by=excluded.updated_by, updated_at=excluded.updated_at""",
            (row["id"], update.instructions, update.diet, json.dumps([m.model_dump() for m in update.medications], ensure_ascii=False), revision + 1, user.id, utc_now()))
        return _care_data(connection, row["id"])


@router.post("/visits/{visit_id}/requests", status_code=201)
def create_visit_request(visit_id: UUID, request: CareRequestCreate, user: CurrentUser):
    with database_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _authorized_visit(connection, visit_id, user, doctor_only=True)
        _ensure_care_tables(connection)
        connection.execute("""INSERT INTO visit_care_requests (id, visit_id, doctor_id, kind, title, instructions, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""", (str(uuid4()), row["id"], user.id, request.kind, request.title, request.instructions, utc_now()))
        return _care_data(connection, row["id"])


@router.post("/visits/{visit_id}/requests/{request_id}/response")
def respond_to_visit_request(visit_id: UUID, request_id: UUID, body: CareRequestResponse, user: CurrentUser):
    if user.role not in ("patient", "caregiver"):
        raise HTTPException(status_code=403, detail="Patient access required")
    with database_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _authorized_visit(connection, visit_id, user)
        _ensure_care_tables(connection)
        existing = connection.execute("SELECT response FROM visit_care_requests WHERE id=? AND visit_id=?", (str(request_id), row["id"])).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Request unavailable")
        if existing["response"] is not None:
            raise HTTPException(status_code=409, detail="A response has already been submitted")
        connection.execute("UPDATE visit_care_requests SET response=?, responded_at=? WHERE id=? AND visit_id=?", (body.response, utc_now(), str(request_id), row["id"]))
        return _care_data(connection, row["id"])


MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
MAX_ATTACHMENTS_PER_REQUEST = 5
ATTACHMENT_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def _valid_attachment(filename: str, content_type: str, data: bytes) -> bool:
    suffix = PurePath(filename).suffix.lower()
    if ATTACHMENT_TYPES.get(suffix) != content_type:
        return False
    if content_type == "application/pdf":
        return data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]
    if content_type == "image/png":
        return len(data) >= 45 and data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR" and data[-12:-8] == b"\x00\x00\x00\x00" and data[-8:-4] == b"IEND"
    if content_type == "image/jpeg":
        return len(data) >= 10 and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")
    return False


@router.post("/visits/{visit_id}/requests/{request_id}/attachments", status_code=201)
async def upload_visit_attachment(visit_id: UUID, request_id: UUID, filename: str, request: Request, user: CurrentUser):
    if user.role not in ("patient", "caregiver"):
        raise HTTPException(status_code=403, detail="Patient access required")
    if not filename or len(filename) > 128 or filename.strip() != filename or any(ord(c) < 32 or ord(c) == 127 or c in "/\\" for c in filename):
        raise HTTPException(status_code=400, detail="Invalid file name")
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if ATTACHMENT_TYPES.get(PurePath(filename).suffix.lower()) != content_type:
        raise HTTPException(status_code=415, detail="Only PDF, PNG and JPEG files are accepted")
    with database_connection() as connection:
        row = _authorized_visit(connection, visit_id, user)
        _ensure_care_tables(connection)
        target = connection.execute("SELECT kind FROM visit_care_requests WHERE id=? AND visit_id=?", (str(request_id), row["id"])).fetchone()
        if target is None or target["kind"] not in ("test", "report"):
            raise HTTPException(status_code=404, detail="Request unavailable")
    declared = request.headers.get("content-length")
    if declared:
        try:
            length = int(declared)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid content length")
        if length < 0 or length > MAX_ATTACHMENT_BYTES:
            raise HTTPException(status_code=413, detail="File must be no larger than 5 MB")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_ATTACHMENT_BYTES:
            raise HTTPException(status_code=413, detail="File must be no larger than 5 MB")
        data.extend(chunk)
    if not _valid_attachment(filename, content_type, data):
        raise HTTPException(status_code=415, detail="File contents do not match a supported PDF, PNG or JPEG")
    with database_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _authorized_visit(connection, visit_id, user)
        _ensure_care_tables(connection)
        target = connection.execute("SELECT kind FROM visit_care_requests WHERE id=? AND visit_id=?", (str(request_id), row["id"])).fetchone()
        if target is None or target["kind"] not in ("test", "report"):
            raise HTTPException(status_code=404, detail="Request unavailable")
        count = connection.execute("SELECT count(*) AS total FROM visit_request_attachments WHERE request_id=?", (str(request_id),)).fetchone()["total"]
        if count >= MAX_ATTACHMENTS_PER_REQUEST:
            raise HTTPException(status_code=409, detail="This request already has five attachments")
        connection.execute("""INSERT INTO visit_request_attachments
            (id, request_id, filename, content_type, content, uploaded_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (str(uuid4()), str(request_id), filename, content_type, bytes(data), user.id, utc_now()))
        return _care_data(connection, row["id"])


@router.get("/visits/{visit_id}/requests/{request_id}/attachments/{attachment_id}")
def download_visit_attachment(visit_id: UUID, request_id: UUID, attachment_id: UUID, user: CurrentUser, view: bool = False):
    with database_connection() as connection:
        connection.execute("BEGIN")
        row = _authorized_visit(connection, visit_id, user)
        _ensure_care_tables(connection)
        attachment = connection.execute("""SELECT a.filename, a.content_type, a.content FROM visit_request_attachments a
            JOIN visit_care_requests r ON r.id=a.request_id WHERE a.id=? AND r.id=? AND r.visit_id=?""",
            (str(attachment_id), str(request_id), row["id"])).fetchone()
        if attachment is None:
            raise HTTPException(status_code=404, detail="Attachment unavailable")
        return Response(content=bytes(attachment["content"]), media_type=attachment["content_type"], headers={
            "Content-Disposition": ("inline" if view else "attachment") + "; filename=\"care-attachment\"; filename*=UTF-8''" + quote(attachment["filename"], safe=""),
            "Content-Security-Policy": "sandbox; default-src 'none'", "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
        })

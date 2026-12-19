"""API routes for patient visits."""

from typing import Annotated, List, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.auth import current_user
from app.database.client import database_connection
from app.pipeline.clinical_facts import SYMPTOMS, extract_clinical_facts
from app.pipeline.conversation_summary import NOT_REPORTED, extract_main_concern
from app.pipeline.intake_state import IntakeState
from app.schemas.auth import AuthUser
from app.schemas.visit import VisitConfirmation, VisitCreate, VisitResponse, VisitListItem
from app.services.ai_intake import refresh_report_with_ai
from app.services.ai_service import suggest_doctor_specialties
from app.services.conversation import save_draft_report
from app.services.storage import _visit_storage_id, get_intake_state, get_visit, insert_visit, list_messages, list_visits, update_visit, utc_now

router = APIRouter(prefix="/visits", tags=["visits"])
CurrentUser = Annotated[AuthUser, Depends(current_user)]


@router.post("/", response_model=VisitResponse, status_code=201)
def create_visit(visit: VisitCreate, user: CurrentUser):
    """Create a patient visit record."""
    try:
        with database_connection() as connection:
            return insert_visit(connection, visit.model_dump(mode="json"), owner_id=user.id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not save the visit") from exc


@router.get("/", response_model=List[VisitListItem])
def list_all_visits(user: CurrentUser):
    """List saved visits for the local demo workspace."""
    try:
        with database_connection() as connection:
            return list_visits(connection, owner_id=user.id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not load visits") from exc


class DoctorChoice(BaseModel):
    method: Literal["patient", "caretai"]
    doctor_id: UUID | None = None


def _confirmed_selection_context(connection, visit_id: UUID, user: AuthUser):
    if user.role not in ("patient", "caregiver"):
        raise HTTPException(status_code=403, detail="Patient access required")
    visit = get_visit(connection, visit_id, owner_id=user.id)
    if visit is None:
        raise HTTPException(status_code=404, detail="Visit not found")
    review = visit.get("review") or {}
    if visit.get("status") != "Confirmed" or review.get("patientConfirmed") is not True:
        raise HTTPException(status_code=409, detail="Confirm the visit before choosing a doctor")
    storage_id = _visit_storage_id(connection, visit_id)
    current = connection.execute(
        "SELECT u.id, u.full_name, u.specialty FROM visit_doctor_assignments a JOIN users u ON u.id=a.doctor_id WHERE a.visit_id=?",
        (storage_id,),
    ).fetchone()
    report = connection.execute(
        "SELECT summary FROM reports WHERE visit_id=? AND status='Draft' ORDER BY updated_at DESC, rowid DESC LIMIT 1",
        (storage_id,),
    ).fetchone()
    doctors = connection.execute(
        "SELECT id, full_name, specialty FROM users WHERE role='doctor' AND specialty IS NOT NULL ORDER BY lower(full_name), id"
    ).fetchall()
    return storage_id, dict(current) if current else None, (report["summary"] if report and report["summary"] else visit.get("summary") or ""), [dict(row) for row in doctors]


async def _suggested_doctors(summary: str, doctors: list[dict]) -> tuple[list[dict], bool]:
    available = list(dict.fromkeys(row["specialty"] for row in doctors))
    specialties = await suggest_doctor_specialties(summary, available)
    if not specialties:
        # No unsupported clinical guess: let the patient choose from the directory.
        return doctors, False
    order = {specialty: index for index, specialty in enumerate(specialties)}
    return sorted((row for row in doctors if row["specialty"] in order), key=lambda row: order[row["specialty"]]), True


@router.get("/{visit_id}/doctor-options")
async def doctor_options(visit_id: UUID, user: CurrentUser):
    with database_connection() as connection:
        _, current, summary, doctors = _confirmed_selection_context(connection, visit_id, user)
    if current:
        return {"assigned": current, "doctors": [], "suggestions_available": False}
    options, suggested = await _suggested_doctors(summary, doctors)
    return {"assigned": None, "doctors": options, "suggestions_available": suggested}


@router.post("/{visit_id}/doctor")
async def select_visit_doctor(visit_id: UUID, choice: DoctorChoice, user: CurrentUser):
    with database_connection() as connection:
        _, current, summary, doctors = _confirmed_selection_context(connection, visit_id, user)
    if current:
        raise HTTPException(status_code=409, detail="A doctor is already assigned to this visit")
    if choice.method == "caretai":
        options, suggested = await _suggested_doctors(summary, doctors)
        if not suggested or not options:
            raise HTTPException(status_code=503, detail="A suggestion is unavailable; please choose a doctor yourself")
        doctor_id = options[0]["id"]
    else:
        doctor_id = str(choice.doctor_id) if choice.doctor_id else ""
        if not any(row["id"] == doctor_id for row in doctors):
            raise HTTPException(status_code=400, detail="Select an available doctor")
    with database_connection() as connection:
        storage_id, current, _, doctors = _confirmed_selection_context(connection, visit_id, user)
        if current:
            raise HTTPException(status_code=409, detail="A doctor is already assigned to this visit")
        selected = next((row for row in doctors if row["id"] == doctor_id), None)
        if selected is None:
            raise HTTPException(status_code=409, detail="The selected doctor is no longer available")
        connection.execute(
            "INSERT INTO visit_doctor_assignments (visit_id, doctor_id, selection_method, assigned_at) VALUES (?, ?, ?, ?)",
            (storage_id, doctor_id, choice.method, utc_now()),
        )
        return {"assigned": selected}


@router.post("/{visit_id}/confirm")
async def confirm_saved_visit(visit_id: UUID, request: VisitConfirmation, user: CurrentUser):
    """Persist the patient's confirmation and refresh the doctor-review draft."""
    try:
        with database_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            visit = get_visit(connection, visit_id, owner_id=user.id)
            if visit is None:
                raise HTTPException(status_code=404, detail="Visit not found")
            if visit.get("status") == "Reviewed":
                raise HTTPException(status_code=409, detail="This visit has already been reviewed; start a follow-up to provide new information")
            stored_state = get_intake_state(connection, visit_id, owner_id=user.id)
            if stored_state is not None:
                intake_state = IntakeState.from_visit(visit, stored_state)
                if not intake_state.completed and not intake_state.stopped_for_safety:
                    raise HTTPException(status_code=409, detail="Please finish the patient interview before confirming")

            previous_review = visit.get("review") or {}
            review = {
                **previous_review,
                "patientConfirmed": True,
                "patientCorrections": request.reviewed_fields,
            }
            # Keep the original submission time on repeat confirmations. Older
            # confirmed visits have no trustworthy timestamp to reconstruct.
            if not previous_review.get("patientConfirmed"):
                review["patientConfirmedAt"] = utc_now()
            updates = {"status": "Confirmed", "review": review}
            not_mentioned = [dict(item) for item in (visit.get("notMentioned") or []) if isinstance(item, dict)]
            for label, value in request.reviewed_fields.items():
                if not isinstance(value, str) or not value.strip():
                    continue
                key = label.casefold().strip()
                clean_value = value.strip().rstrip(" .,!?:;")
                if any(term in key for term in ("timeline", "onset", "duration", "course")):
                    updates["onset"] = clean_value
                    matching = [item for item in not_mentioned if any(term in str(item.get("label", "")).casefold() for term in ("timeline", "onset", "duration", "course"))]
                    if not matching:
                        matching = [{"label": "Onset and course"}]
                        not_mentioned.append(matching[0])
                    for item in matching:
                        item.update({"value": clean_value, "status": "reported"})
                symptom = next((name for name, pattern in SYMPTOMS if key == name.casefold() or pattern.search(label)), None)
                if symptom:
                    folded = clean_value.casefold()
                    status = "denied" if folded in {"no", "none", "denied", "negative"} or folded.startswith(("no ", "not ", "without ")) else "uncertain" if any(term in folded for term in ("maybe", "unsure", "uncertain", "not sure")) else "reported"
                    symptom_row = next((item for item in not_mentioned if str(item.get("label", "")).casefold() == symptom.casefold()), None)
                    if symptom_row is None:
                        symptom_row = {"label": symptom, "question_id": "patient_review"}
                        not_mentioned.append(symptom_row)
                    symptom_row.update({"value": clean_value, "status": status, "question_id": symptom_row.get("question_id") or "patient_review"})
                else:
                    matching = next((item for item in not_mentioned if str(item.get("label", "")).casefold() == key), None)
                    if matching is not None:
                        matching.update({"value": clean_value, "status": "reported"})
            if not_mentioned != visit.get("notMentioned", []):
                updates["notMentioned"] = not_mentioned
            corrected_concern = next(
                (value for label, value in request.reviewed_fields.items()
                 if label.casefold() in {"main concern", "concern", "chief complaint", "chief concern"}
                 and value.strip()),
                None,
            )
            if corrected_concern:
                normalized_concern = extract_main_concern(corrected_concern)
                if normalized_concern != NOT_REPORTED:
                    updates["mainConcern"] = normalized_concern
            updated_visit = update_visit(connection, visit_id, updates)
            assert updated_visit is not None
            report = save_draft_report(connection, updated_visit, list_messages(connection, visit_id, owner_id=user.id))
        report = await refresh_report_with_ai(visit_id) or report
        with database_connection() as connection:
            confirmed_visit = get_visit(connection, visit_id, owner_id=user.id)
            assert confirmed_visit is not None
            messages = list_messages(connection, visit_id, owner_id=user.id)
            return {
                "visit": {
                    **confirmed_visit,
                    "clinicalFacts": extract_clinical_facts(confirmed_visit, messages),
                },
                "report": report,
            }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not confirm the visit") from exc


@router.get("/{visit_id}", response_model=VisitResponse)
def get_one_visit(visit_id: UUID, user: CurrentUser):
    """Get a saved visit by ID."""
    try:
        with database_connection() as connection:
            visit = get_visit(connection, visit_id, owner_id=user.id)
            if visit is None:
                raise HTTPException(status_code=404, detail="Visit not found")
            return {
                **visit,
                "clinicalFacts": extract_clinical_facts(visit, list_messages(connection, visit_id, owner_id=user.id)),
            }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not load the visit") from exc

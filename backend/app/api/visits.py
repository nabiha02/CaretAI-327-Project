"""API routes for patient visits."""

from typing import Annotated, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import current_user
from app.database.client import database_connection
from app.pipeline.clinical_facts import SYMPTOMS, extract_clinical_facts
from app.pipeline.conversation_summary import NOT_REPORTED, extract_main_concern
from app.pipeline.intake_state import IntakeState
from app.schemas.auth import AuthUser
from app.schemas.visit import VisitConfirmation, VisitCreate, VisitResponse, VisitListItem
from app.services.ai_intake import refresh_report_with_ai
from app.services.conversation import save_draft_report
from app.services.storage import get_intake_state, get_visit, insert_visit, list_messages, list_visits, update_visit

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


@router.post("/{visit_id}/confirm")
async def confirm_saved_visit(visit_id: UUID, request: VisitConfirmation, user: CurrentUser):
    """Persist the patient's confirmation and refresh the doctor-review draft."""
    try:
        with database_connection() as connection:
            visit = get_visit(connection, visit_id, owner_id=user.id)
            if visit is None:
                raise HTTPException(status_code=404, detail="Visit not found")
            stored_state = get_intake_state(connection, visit_id, owner_id=user.id)
            if stored_state is not None:
                intake_state = IntakeState.from_visit(visit, stored_state)
                if not intake_state.completed and not intake_state.stopped_for_safety:
                    raise HTTPException(status_code=409, detail="Please finish the patient interview before confirming")

            review = {
                **(visit.get("review") or {}),
                "patientConfirmed": True,
                "patientCorrections": request.reviewed_fields,
            }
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

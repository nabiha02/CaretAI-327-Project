"""Patient conversation endpoints that save an evidence-preserving draft."""

import logging
import time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import current_user
from app.database.client import database_connection
from app.pipeline.clinical_facts import extract_clinical_facts
from app.pipeline.intake_state import IntakeState
from app.pipeline.safety_checks import assess_safety
from app.schemas.auth import AuthUser
from app.schemas.conversation import ConversationMessageCreate, ConversationStart
from app.services.ai_intake import (
    refresh_report_with_ai,
    suggest_followup_question,
    suggest_initial_question,
)
from app.services.conversation import (
    record_patient_message,
    save_draft_report,
    start_conversation,
)
from app.services.storage import get_intake_state, get_visit, list_messages

router = APIRouter(prefix="/conversations", tags=["conversations"])
CurrentUser = Annotated[AuthUser, Depends(current_user)]
logger = logging.getLogger(__name__)


@router.post("/safety-screen")
def screen_voice_draft(request: ConversationMessageCreate, user: CurrentUser):
    """Screen unsaved recognized words; do not create a visit or persist the draft."""
    assessment = assess_safety(request.text, "English")
    return {"urgent": assessment.urgent, "matched_sign": assessment.matched_sign}


@router.post("", status_code=201)
async def create_conversation(request: ConversationStart, user: CurrentUser):
    """Start an intake with AI-guided questions and deterministic fallback."""
    request_started = time.perf_counter()
    historical_concern = ""
    if request.follow_up_of:
        with database_connection() as connection:
            parent = get_visit(connection, request.follow_up_of, owner_id=user.id)
        if parent is None:
            raise HTTPException(status_code=404, detail="Previous visit not found")
        historical_concern = str(parent.get("mainConcern") or "")
    ai_started = time.perf_counter()
    if request.follow_up_of:
        ai_question = await suggest_initial_question(request.main_concern, request.language, request.reporter, historical_concern=historical_concern)
    else:
        ai_question = await suggest_initial_question(request.main_concern, request.language, request.reporter)
    ai_ms = (time.perf_counter() - ai_started) * 1000
    storage_started = time.perf_counter()
    with database_connection() as connection:
        result = start_conversation(
            connection,
            main_concern=request.main_concern,
            mode=request.mode,
            language=request.language,
            reporter=request.reporter,
            ai_question=ai_question,
            owner_id=user.id,
            follow_up_of=str(request.follow_up_of) if request.follow_up_of else None,
            historical_concern=historical_concern,
        )
    storage_ms = (time.perf_counter() - storage_started) * 1000
    report_started = time.perf_counter()
    report_ms = 0.0
    if result.get("draft_report") and not result.get("progress", {}).get("stopped_for_safety"):
        result["draft_report"] = await refresh_report_with_ai(result["visit"]["id"]) or result["draft_report"]
        report_ms = (time.perf_counter() - report_started) * 1000
    logger.info(
        "conversation_start_timing total_ms=%.1f interview_ai_ms=%.1f storage_ms=%.1f report_refresh_ms=%.1f",
        (time.perf_counter() - request_started) * 1000,
        ai_ms,
        storage_ms,
        report_ms,
    )
    return result


@router.get("/{visit_id}")
def get_conversation(visit_id: UUID, user: CurrentUser):
    """Retrieve a saved visit and its complete message transcript."""
    with database_connection() as connection:
        visit = get_visit(connection, visit_id, owner_id=user.id)
        if visit is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        state = IntakeState.from_visit(visit, get_intake_state(connection, visit_id, owner_id=user.id))
        messages = list_messages(connection, visit_id, owner_id=user.id)
        return {
            "visit": {**visit, "clinicalFacts": extract_clinical_facts(visit, messages)},
            "messages": messages,
            "progress": state.progress,
        }


@router.post("/{visit_id}/messages")
async def add_patient_message(visit_id: UUID, request: ConversationMessageCreate, user: CurrentUser):
    """Save a reply, screen safety first, then advance the structured intake."""
    request_started = time.perf_counter()
    storage_read_started = time.perf_counter()
    with database_connection() as connection:
        visit = get_visit(connection, visit_id, owner_id=user.id)
        stored_state = get_intake_state(connection, visit_id, owner_id=user.id)
        messages = list_messages(connection, visit_id, owner_id=user.id) if visit is not None else []
        if visit is not None and visit.get("follow_up_of"):
            parent = get_visit(connection, visit["follow_up_of"], owner_id=user.id)
            if parent is not None:
                visit["_historical_concern"] = str(parent.get("mainConcern") or "")
    storage_read_ms = (time.perf_counter() - storage_read_started) * 1000
    if visit is None or stored_state is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    state_before = IntakeState.from_visit(visit, stored_state)
    ai_started = time.perf_counter()
    ai_question = await suggest_followup_question(visit, stored_state, messages, request.text)
    ai_ms = (time.perf_counter() - ai_started) * 1000
    storage_write_started = time.perf_counter()
    with database_connection() as connection:
        result = record_patient_message(connection, visit_id, request.text, ai_question=ai_question)
        if result is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
    storage_write_ms = (time.perf_counter() - storage_write_started) * 1000

    report_ms = 0.0
    progress = result.get("progress", {})
    just_completed = not state_before.completed and not state_before.stopped_for_safety
    if result.get("draft_report") and just_completed and not progress.get("stopped_for_safety"):
        report_started = time.perf_counter()
        result["draft_report"] = await refresh_report_with_ai(visit_id) or result["draft_report"]
        report_ms = (time.perf_counter() - report_started) * 1000
    logger.info(
        "conversation_message_timing total_ms=%.1f storage_read_ms=%.1f interview_ai_ms=%.1f storage_write_ms=%.1f report_refresh_ms=%.1f",
        (time.perf_counter() - request_started) * 1000,
        storage_read_ms,
        ai_ms,
        storage_write_ms,
        report_ms,
    )
    return result


@router.post("/{visit_id}/draft-report", status_code=201)
async def create_or_refresh_draft_report(visit_id: UUID, user: CurrentUser):
    """Save a doctor-review draft, even when the intake is incomplete."""
    request_started = time.perf_counter()
    storage_started = time.perf_counter()
    with database_connection() as connection:
        visit = get_visit(connection, visit_id, owner_id=user.id)
        if visit is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        messages = list_messages(connection, visit_id, owner_id=user.id)
        report = save_draft_report(connection, visit, messages)
        fresh_visit = get_visit(connection, visit_id, owner_id=user.id)
    storage_ms = (time.perf_counter() - storage_started) * 1000
    ai_started = time.perf_counter()
    report = await refresh_report_with_ai(visit_id) or report
    ai_ms = (time.perf_counter() - ai_started) * 1000
    logger.info(
        "conversation_report_timing total_ms=%.1f storage_ms=%.1f report_ai_ms=%.1f",
        (time.perf_counter() - request_started) * 1000,
        storage_ms,
        ai_ms,
    )
    assert fresh_visit is not None
    return {
        "report": report,
        "visit": {
            **fresh_visit,
            "clinicalFacts": extract_clinical_facts(fresh_visit, messages),
        },
    }

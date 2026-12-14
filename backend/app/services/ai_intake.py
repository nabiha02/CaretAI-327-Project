"""AI orchestration around the existing deterministic CARETAI pipeline."""

import logging
import re
from dataclasses import replace
from typing import Any

from app.database.client import database_connection
from app.pipeline.conversation_summary import derive_main_concern, extract_main_concern, has_substantive_concern
from app.pipeline.draft_generation import build_draft_report
from app.pipeline.clinical_facts import extract_clinical_facts
from app.pipeline.clinical_question_bank import domains_for_concern, explicit_coverage_ids, matching_complaints
from app.pipeline.fact_extraction import (
    extract_fact,
    extract_reliable_prefilled_facts,
)
from app.pipeline.intake_state import IntakeState
from app.pipeline.question_selection import FINAL_OPEN_QUESTION_ID, QUESTION_BY_ID, eligible_questions
from app.pipeline.safety_checks import assess_safety
from app.services.ai_service import (
    AIServiceError,
    generate_next_interview_turn,
    is_ai_enabled,
    organize_report_evidence,
)
from app.services.storage import (
    get_intake_state,
    get_visit,
    list_messages,
    list_reports,
    update_report,
)


logger = logging.getLogger(__name__)


def _controlled_fallback(reason: str) -> dict[str, str]:
    return {"action": "controlled_fallback", "fallback_reason": reason}


async def suggest_initial_question(
    main_concern: str,
    language: str,
    reporter: str,
    historical_concern: str = "",
) -> dict[str, Any] | None:
    """Select a relevant first question, after deterministic safety screening."""
    if assess_safety(main_concern, language).urgent or not has_substantive_concern(main_concern):
        return None
    if not is_ai_enabled():
        logger.info("interview_fallback reason=craftx_disabled_or_unconfigured")
        return _controlled_fallback("craftx_disabled_or_unconfigured")
    prefilled = extract_reliable_prefilled_facts(main_concern)
    primary_concern = extract_main_concern(main_concern)
    question_concern = primary_concern if matching_complaints(primary_concern) else historical_concern or primary_concern
    state = IntakeState(
        covered_fact_ids=frozenset({"main_concern", *prefilled.keys()}),
        main_concern=question_concern,
    )
    state = state.cover(explicit_coverage_ids(question_concern, main_concern))
    history = [{"author": reporter, "text": main_concern}]
    try:
        turn = await generate_next_interview_turn(
            history,
            eligible_questions(state, question_concern),
            language,
            main_concern=main_concern,
            historical_concern=historical_concern,
            known_facts=extract_clinical_facts({"mainConcern": main_concern}, history),
            coverage=state.clinical_coverage,
            asked_question_ids=state.asked_question_ids,
        )
        if turn is None:
            logger.warning("interview_fallback reason=no_valid_provider_turn")
            return _controlled_fallback("no_valid_provider_turn")
        if turn.get("action") == "controlled_fallback":
            logger.warning("interview_fallback reason=%s", turn.get("fallback_reason", "invalid_provider_output"))
            return turn
        return {**turn, "origin": "ai_generated"}
    except AIServiceError as exc:
        reason = "provider_output_truncated" if "truncated" in str(exc).casefold() else "provider_error"
        logger.warning("interview_fallback reason=%s", reason)
        return _controlled_fallback(reason)


async def suggest_followup_question(
    visit: dict[str, Any],
    stored_state: Any,
    messages: list[dict[str, Any]],
    patient_text: str,
) -> dict[str, Any] | None:
    """Prepare the next model turn without changing persisted state or bypassing safety."""
    language = visit.get("language", "English")
    if assess_safety(patient_text, language).urgent:
        return None
    if not is_ai_enabled():
        logger.info("interview_fallback reason=craftx_disabled_or_unconfigured")
        return _controlled_fallback("craftx_disabled_or_unconfigured")

    state = IntakeState.from_visit(visit, stored_state)
    historical_concern = str(visit.get("_historical_concern") or "")
    if not matching_complaints(state.main_concern) and historical_concern:
        state = replace(state, main_concern=historical_concern)
    if state.completed or state.stopped_for_safety:
        return None
    pending_question = QUESTION_BY_ID.get(state.pending_question_id or "")
    if pending_question is None:
        return None
    is_final_open_question = pending_question.get("id") == FINAL_OPEN_QUESTION_ID
    if is_final_open_question and re.fullmatch(
        r"\s*(?:no(?:[, ]+(?:that's all|that is all|nothing else|no further information))?|nope|nothing else|that's all|that is all|all done|no further information|nothing to add)[.!\s]*",
        patient_text,
        re.I,
    ):
        return {"action": "complete_interview", "completion": True}

    fact = extract_fact(pending_question, patient_text)
    concern = derive_main_concern(
        [*messages, {"author": "Patient", "text": patient_text}],
        visit.get("mainConcern"),
    )
    primary_concern = extract_main_concern(concern)
    question_concern = primary_concern if matching_complaints(primary_concern) else historical_concern or primary_concern
    prefilled = (
        extract_reliable_prefilled_facts(patient_text)
        if pending_question.get("key") == "mainConcern" and has_substantive_concern(concern)
        else {}
    )
    covered = tuple(dict.fromkeys((*fact.covered_fact_ids, *prefilled.keys())))
    next_state = replace(
        state.record_answer(
            covered,
            unknown_question_id=pending_question["id"] if fact.response_status == "unknown" else None,
            uncertain_question_id=pending_question["id"] if fact.response_status == "uncertain" else None,
            declined_question_id=pending_question["id"] if fact.response_status == "declined" else None,
            denied_question_id=pending_question["id"] if fact.response_status == "denied" else None,
            not_relevant_question_id=pending_question["id"] if fact.response_status == "not_relevant" else None,
            unanswered_question_id=pending_question["id"] if fact.response_status == "unanswered" else None,
        ),
        main_concern=question_concern,
    )
    reporter = next(
        (item["author"] for item in messages if item.get("author") in {"Patient", "Caregiver"}),
        "Patient",
    )
    history = [*messages, {"author": reporter, "text": patient_text}]
    volunteered_domains = {
        domain_id
        for item in history
        if item.get("author") in {"Patient", "Caregiver"} and isinstance(item.get("text"), str)
        for domain_id in explicit_coverage_ids(question_concern, item["text"])
    }
    next_state = next_state.cover(volunteered_domains)
    candidates = eligible_questions(next_state, question_concern)
    if is_final_open_question:
        seen = {item["id"] for item in candidates}
        for complaint_id in matching_complaints(patient_text):
            for item in domains_for_concern(complaint_id):
                if item["id"] not in seen and item["id"] not in next_state.asked_question_ids and item["id"] not in next_state.covered_fact_ids:
                    candidates.append(item)
                    seen.add(item["id"])
    if not candidates:
        return None
    try:
        turn = await generate_next_interview_turn(
            history,
            candidates,
            language,
            main_concern=concern,
            historical_concern=historical_concern,
            known_facts=extract_clinical_facts({**visit, "mainConcern": concern}, history),
            coverage=next_state.clinical_coverage,
            asked_question_ids=state.asked_question_ids,
        )
        if turn is None:
            logger.warning("interview_fallback reason=no_valid_provider_turn")
            return _controlled_fallback("no_valid_provider_turn")
        if turn.get("action") == "controlled_fallback":
            logger.warning("interview_fallback reason=%s", turn.get("fallback_reason", "invalid_provider_output"))
            return turn
        return {**turn, "origin": "ai_generated"}
    except AIServiceError as exc:
        reason = "provider_output_truncated" if "truncated" in str(exc).casefold() else "provider_error"
        logger.warning("interview_fallback reason=%s", reason)
        return _controlled_fallback(reason)


async def refresh_report_with_ai(visit_id: Any) -> dict[str, Any] | None:
    """Add a source-linked AI summary and excerpt grouping to an existing draft."""
    if not is_ai_enabled():
        return None
    with database_connection() as connection:
        visit = get_visit(connection, visit_id)
        if visit is None:
            return None
        state = IntakeState.from_visit(visit, get_intake_state(connection, visit_id))
        if state.stopped_for_safety:
            return None
        messages = list_messages(connection, visit_id)
        report = next(iter(list_reports(connection, visit_id, status="Draft")), None)
    if report is None:
        return None

    try:
        evidence = await organize_report_evidence(
            messages,
            intake_fields=visit.get("notMentioned", []),
        )
    except AIServiceError:
        logger.warning("CraftX report request failed; keeping the deterministic saved draft.")
        return None
    if not evidence:
        return None

    summary = build_draft_report(visit, messages, ai_evidence=evidence)
    with database_connection() as connection:
        return update_report(connection, report["id"], {"summary": summary})

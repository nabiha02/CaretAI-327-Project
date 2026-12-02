"""Coordinate adaptive questions, safety stops, and SQLite-backed drafts."""

import logging
import re
import sqlite3
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from app.pipeline.clinical_facts import extract_clinical_facts, format_clinical_summary
from app.pipeline.clinical_question_bank import (
    completion_domain_ids,
    required_question_ids,
    explicit_coverage_ids,
    domains_for_concern,
    matching_complaints,
)
from app.pipeline.conversation_summary import NOT_REPORTED, derive_main_concern, extract_main_concern, has_substantive_concern
from app.pipeline.draft_generation import build_draft_report
from app.pipeline.fact_extraction import (
    apply_fact,
    apply_reliable_prefilled_facts,
    extract_fact,
    extract_reliable_prefilled_facts,
)
from app.pipeline.intake_state import FALLBACK_RELEVANCE_THRESHOLD, IntakeState
from app.pipeline.question_deduplication import build_question_history, is_semantic_duplicate
from app.pipeline.question_selection import (
    FINAL_OPEN_QUESTION,
    FINAL_OPEN_QUESTION_ID,
    MAIN_CONCERN_QUESTION,
    QUESTION_BY_ID,
    adaptive_fallback_suggestion,
    eligible_questions,
    question_text,
    select_next_question,
)
from app.pipeline.safety_checks import assess_safety
from app.services.storage import (
    get_intake_state,
    get_visit,
    insert_message,
    insert_report,
    insert_visit,
    list_messages,
    list_reports,
    update_report,
    update_visit,
)


logger = logging.getLogger(__name__)


def _state_for_visit(visit: dict[str, Any], stored: Any) -> IntakeState:
    return IntakeState.from_visit(visit, stored)


def _select_turn_question(
    state: IntakeState,
    language: str,
    suggestion: dict[str, Any] | None = None,
    main_concern: str = "",
    conversation: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, str] | None, str | None]:
    history = build_question_history(conversation or [], state.asked_question_ids)
    candidate_questions = list(eligible_questions(state, main_concern))
    if FINAL_OPEN_QUESTION_ID in state.asked_question_ids:
        from app.pipeline.clinical_question_bank import matching_complaints

        seen = {item["id"] for item in candidate_questions}
        for message in conversation or []:
            if message.get("author") not in {"Patient", "Caregiver"} or not isinstance(message.get("text"), str):
                continue
            for complaint_id in matching_complaints(message["text"]):
                for item in domains_for_concern(complaint_id):
                    if item["id"] not in seen and item["id"] not in state.asked_question_ids and item["id"] not in state.covered_fact_ids:
                        candidate_questions.append(item)
                        seen.add(item["id"])
    eligible_by_id = {item["id"]: item for item in candidate_questions}
    if isinstance(suggestion, dict) and suggestion.get("action") == "complete_interview":
        required_ids = set(required_question_ids(main_concern, state.unanswered_domain_ids))
        eligible_by_id = {
            question_id: item for question_id, item in eligible_by_id.items()
            if question_id in required_ids
        }
    elif isinstance(suggestion, dict) and suggestion.get("fallback_reason"):
        if state.clinical_coverage["completion_ready"]:
            eligible_by_id = {
                question_id: item for question_id, item in eligible_by_id.items()
                if item.get("priority", 0) >= FALLBACK_RELEVANCE_THRESHOLD
            }
        else:
            required_ids = set(required_question_ids(main_concern, state.unanswered_domain_ids))
            allow_alternative = len((state.unknown_domain_ids | state.uncertain_domain_ids) & required_ids) >= 3
            eligible_by_id = {
                question_id: item for question_id, item in eligible_by_id.items()
                if question_id in required_ids
                or (allow_alternative and item.get("priority", 0) >= FALLBACK_RELEVANCE_THRESHOLD)
            }
    if isinstance(suggestion, dict) and suggestion.get("action") not in {"complete_interview", "controlled_fallback"}:
        domain_id = suggestion.get("domain_id") or suggestion.get("topic") or suggestion.get("question_id")
        candidate = eligible_by_id.get(domain_id)
        dynamic_text = suggestion.get("question")
        rejection_reason = None
        if candidate is None:
            rejection_reason = "clinical_domain_not_eligible"
        elif not isinstance(dynamic_text, str) or not 0 < len(dynamic_text) <= 360 or dynamic_text.count("?") + dynamic_text.count("؟") != 1:
            rejection_reason = "invalid_question_text"
        elif is_semantic_duplicate(dynamic_text, domain_id, history, reason=str(suggestion.get("reason") or "")):
            rejection_reason = "semantic_duplicate"
        if rejection_reason is None:
            return candidate, " ".join(dynamic_text.split())
        suggestion["selection_rejection_reason"] = rejection_reason

    # Use the bank only as a fallback, and exclude any semantic domain already asked.
    for question in eligible_by_id.values():
        fallback_text = question_text(question, language)
        if not is_semantic_duplicate(fallback_text, question["id"], history):
            return question, fallback_text
    return None, None


def _log_question_origin(
    question: dict[str, str] | None,
    displayed_text: str | None,
    ai_question: dict[str, Any] | None,
    fallback_suggestion: dict[str, Any] | None = None,
    conversation: list[dict[str, Any]] | None = None,
    asked_question_ids: tuple[str, ...] | list[str] = (),
) -> None:
    if question is None or not displayed_text:
        return
    history = build_question_history(conversation or [], asked_question_ids)
    previous_ref = history[-1].get("question_id") if history else None
    accepted = (
        isinstance(ai_question, dict)
        and ai_question.get("action") not in {"controlled_fallback", "complete_interview"}
        and (ai_question.get("domain_id") or ai_question.get("topic") or ai_question.get("question_id")) == question["id"]
        and ai_question.get("question") == displayed_text
    )
    if accepted:
        origin = "ai_generated"
        ai_rejection_reason = "none"
        fallback_reason = "none"
    else:
        origin = "rule_based_fallback"
        if isinstance(ai_question, dict) and ai_question.get("action") == "controlled_fallback":
            fallback_reason = str(ai_question.get("fallback_reason") or "provider_error")
        elif isinstance(ai_question, dict) and ai_question.get("selection_rejection_reason"):
            fallback_reason = str(ai_question["selection_rejection_reason"])
        elif isinstance(ai_question, dict) and ai_question.get("action") == "complete_interview":
            fallback_reason = "model_requested_completion_before_required_coverage"
        elif ai_question is None and isinstance(fallback_suggestion, dict):
            fallback_reason = "provider_unavailable_or_disabled"
        else:
            fallback_reason = "no_rule_candidate"
        ai_rejection_reason = fallback_reason
    logger.info(
        "interview_question_diagnostic origin=%s clinical_domain=%s previous_question_ref=%s "
        "duplicate_detection=passed ai_response_accepted=%s ai_rejection_reason=%s fallback_reason=%s",
        origin,
        question["id"],
        previous_ref or "none",
        str(bool(accepted)).lower(),
        ai_rejection_reason,
        fallback_reason,
    )


def _intake_domains(concern: str) -> list[dict[str, Any]]:
    domains = domains_for_concern(concern)
    if domains:
        return domains
    return [
        QUESTION_BY_ID[domain_id]
        for domain_id in completion_domain_ids(concern)
        if domain_id in QUESTION_BY_ID
    ]


def _ensure_domain_fields(
    visit: dict[str, Any],
    concern: str,
    covered_fact_ids: frozenset[str] = frozenset(),
    source_text: str = "",
) -> list[dict[str, Any]]:
    """Keep a not-asked/answered record for each complaint and baseline domain."""
    details = [dict(item) for item in (visit.get("notMentioned") or []) if isinstance(item, dict)]
    for domain in _intake_domains(concern):
        matching = next((item for item in details if (
            item.get("question_id") == domain["id"] or item.get("label") == domain["label"]
        )), None)
        if matching is None:
            matching = {
                "label": domain["label"],
                "value": "Not yet asked",
                "question_id": domain["id"],
                "status": "not_asked",
            }
            details.append(matching)
        else:
            matching.setdefault("question_id", domain["id"])
            matching.setdefault("status", "not_asked" if str(matching.get("value", "")).casefold() == "not yet asked" else "reported")
        if domain["id"] in covered_fact_ids and source_text and matching.get("status") == "not_asked":
            matching.update({"value": source_text, "status": "reported"})
    return details


def _state_fields(state: IntakeState) -> dict[str, Any]:
    return {
        "intake_step": state.answered,
        "completed": int(state.completed or state.stopped_for_safety),
        "askedQuestionIds": list(state.asked_question_ids),
        "coveredFactIds": sorted(state.covered_fact_ids),
        "safetyEscalated": state.stopped_for_safety,
    }


def _no_additional_information(text: str) -> bool:
    return bool(re.fullmatch(
        r"\s*(?:no(?:[, ]+(?:that's all|that is all|nothing else|no further information))?|nope|nothing else|that's all|that is all|all done|no further information|nothing to add)[.!\s]*",
        text,
        re.I,
    ))


def _completion_text(language: str, at_limit: bool = False) -> str:
    if language == "বাংলা":
        return (
            "আপনার জানানো প্রাসঙ্গিক তথ্য ডাক্তারের পর্যালোচনার জন্য সংরক্ষণ করা হয়েছে। "
            "অজানা বা এখনো না-জানা তথ্য খসড়ায় আলাদা করে রাখা হয়েছে।"
        )
    if at_limit:
        return (
            "Thanks for sharing that. I’ve saved your answers for review. Anything not "
            "established is marked for the doctor; this is not a complete medical assessment."
        )
    return (
        "The relevant areas for this preliminary history have been explored. Your responses "
        "are saved for doctor review, with anything unknown or unasked still marked in the draft."
    )


def start_conversation(
    connection: sqlite3.Connection,
    *,
    main_concern: str,
    mode: str,
    language: str,
    reporter: str,
    ai_question: dict[str, Any] | None = None,
    owner_id: str | None = None,
    follow_up_of: str | None = None,
    historical_concern: str = "",
) -> dict[str, Any]:
    original_opening = main_concern
    safety = assess_safety(original_opening, language)
    has_concern = has_substantive_concern(original_opening)
    concern = extract_main_concern(original_opening) if has_concern else NOT_REPORTED
    prefilled = extract_reliable_prefilled_facts(original_opening) if has_concern else {}
    covered = {"main_concern", *prefilled.keys()} if has_concern else set()
    question_concern = concern if matching_complaints(concern) else historical_concern or concern
    state = IntakeState(covered_fact_ids=frozenset(covered), main_concern=question_concern)
    if has_concern:
        state = state.cover(explicit_coverage_ids(question_concern, original_opening))
    if safety.urgent:
        question, suggested_text = None, None
    elif not has_concern:
        question, suggested_text = MAIN_CONCERN_QUESTION, question_text(MAIN_CONCERN_QUESTION, language)
    else:
        fallback_suggestion = adaptive_fallback_suggestion(state, question_concern, language)
        if isinstance(ai_question, dict) and ai_question.get("action") == "controlled_fallback":
            suggestion = (
                {**fallback_suggestion, "fallback_reason": ai_question.get("fallback_reason")}
                if fallback_suggestion is not None else ai_question
            )
        else:
            suggestion = ai_question if ai_question is not None else fallback_suggestion
        completion_requested = isinstance(suggestion, dict) and (
            suggestion.get("action") == "complete_interview" or suggestion.get("completion") is True
        )
        if completion_requested and state.clinical_coverage["completion_ready"]:
            question, suggested_text = FINAL_OPEN_QUESTION, question_text(FINAL_OPEN_QUESTION, language)
        else:
            question, suggested_text = _select_turn_question(
                state, language, suggestion, question_concern,
                conversation=[{"author": "Patient", "text": original_opening}],
            )
            if question is None and state.clinical_coverage["completion_ready"]:
                question, suggested_text = FINAL_OPEN_QUESTION, question_text(FINAL_OPEN_QUESTION, language)
    if safety.urgent:
        state = state.escalate()
    elif question is not None:
        state = state.mark_asked(question["id"])
    else:
        state = state.finish()

    now = datetime.now(timezone.utc).date().isoformat()
    not_mentioned = [
        {
            "label": item["label"],
            "value": original_opening if item["id"] in state.covered_fact_ids else "Not yet asked",
            "question_id": item["id"],
            "status": "reported" if item["id"] in state.covered_fact_ids else "not_asked",
        }
        for item in _intake_domains(question_concern) if has_concern
    ]
    if not has_concern:
        not_mentioned = [
            {
                "label": item["label"], "value": "Not yet asked",
                "question_id": item["id"], "status": "not_asked",
            }
            for item in QUESTION_BY_ID.values() if item.get("id") in {"onset", "pattern", "daily_impact", "other_details", "prior_episode", "health_history", "medications", "allergies"}
        ]
    visit = insert_visit(
        connection,
        {
            "date": now,
            "mode": mode,
            "language": language,
            "status": "In Progress",
            "duration": None,
            "mainConcern": concern,
            "onset": prefilled.get("onset", "Not provided yet"),
            "pattern": None,
            "reportedInformation": [],
            "quotes": [original_opening],
            "summary": "Intake in progress; a doctor-review draft has not been created yet.",
            "notMentioned": not_mentioned,
            "review": {"status": "Waiting for doctor review"},
            "recommendations": None,
            "followup": None,
            "follow_up_of": follow_up_of,
            "askedQuestionIds": list(state.asked_question_ids),
            "coveredFactIds": sorted(state.covered_fact_ids),
            "safetyEscalated": state.stopped_for_safety,
        },
        intake_step=state.answered,
        completed=state.completed,
        owner_id=owner_id,
    )
    patient_message = insert_message(connection, visit["id"], reporter, original_opening)
    assistant_text = safety.response if safety.urgent else (
        suggested_text if question is not None and suggested_text
        else _completion_text(language)
    )
    if question is not None and not safety.urgent:
        _log_question_origin(
            question, assistant_text, ai_question,
            fallback_suggestion if has_concern else None,
            conversation=[{"author": "Patient", "text": original_opening}],
            asked_question_ids=state.asked_question_ids,
        )
    else:
        logger.info("displayed_question origin=none reason=%s", "safety_stop" if safety.urgent else "complete")
    assistant_message = insert_message(connection, visit["id"], "CARETAI", assistant_text)

    report = save_draft_report(connection, get_visit(connection, visit["id"]), list_messages(connection, visit["id"])) if state.completed else None
    return {
        "visit": {
            **get_visit(connection, visit["id"]),
            "clinicalFacts": extract_clinical_facts(
                get_visit(connection, visit["id"]), list_messages(connection, visit["id"])
            ),
        },
        "messages": [patient_message, assistant_message],
        "progress": state.progress,
        "next_question": None if safety.urgent or question is None else assistant_text,
        "draft_report": report,
    }


def record_patient_message(
    connection: sqlite3.Connection,
    visit_id: Any,
    text: str,
    ai_question: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    visit = get_visit(connection, visit_id)
    if visit is None:
        return None
    stored = get_intake_state(connection, visit_id)
    if stored is None:
        return None

    state = _state_for_visit(visit, stored)
    parent = get_visit(connection, visit["follow_up_of"], owner_id=visit.get("owner_id")) if visit.get("follow_up_of") else None
    historical_concern = str(parent.get("mainConcern") or "") if parent else ""
    if not matching_complaints(state.main_concern) and historical_concern:
        state = replace(state, main_concern=historical_concern)
    messages = list_messages(connection, visit_id)
    reporter = next(
        (message["author"] for message in messages if message["author"] in {"Patient", "Caregiver"}),
        "Patient",
    )
    patient_message = insert_message(connection, visit_id, reporter, text)
    safety = assess_safety(text, visit["language"])

    if state.completed or state.stopped_for_safety:
        updates = apply_fact(visit, extract_fact(None, text), patient_message.get("id"))
        derived_concern = derive_main_concern([*messages, patient_message], visit.get("mainConcern"))
        if derived_concern != NOT_REPORTED:
            updates["mainConcern"] = extract_main_concern(derived_concern)
        next_state = state.escalate() if safety.urgent else state
        update_visit(connection, visit_id, {**updates, **_state_fields(next_state)})
        assistant_text = safety.response if safety.urgent else (
            "Your update is saved and the doctor-review draft has been refreshed."
            if visit["language"] == "English"
            else "আপনার নতুন তথ্য সংরক্ষণ করা হয়েছে এবং ডাক্তারের পর্যালোচনার খসড়াটি হালনাগাদ হয়েছে।"
        )
        assistant_message = insert_message(connection, visit_id, "CARETAI", assistant_text)
        fresh_visit = get_visit(connection, visit_id)
        assert fresh_visit is not None
        report = save_draft_report(connection, fresh_visit, list_messages(connection, visit_id))
        fresh_visit = get_visit(connection, visit_id)
        assert fresh_visit is not None
        return {
            "visit": {
                **fresh_visit,
                "clinicalFacts": extract_clinical_facts(fresh_visit, list_messages(connection, visit_id)),
            },
            "message": patient_message,
            "assistant_message": assistant_message,
            "progress": next_state.progress,
            "next_question": None,
            "draft_report": report,
        }

    pending_id = state.pending_question_id
    question = QUESTION_BY_ID.get(pending_id) if pending_id else None
    if pending_id == FINAL_OPEN_QUESTION_ID and question is not None:
        final_fact = extract_fact(question, text)
        if _no_additional_information(text):
            updates = apply_fact(visit, extract_fact(None, text), patient_message.get("id"))
            next_state = state.record_answer(()).finish()
            assistant_text = _completion_text(visit["language"])
            next_question = None
        else:
            updates = apply_fact(visit, final_fact, patient_message.get("id"))
            current_concern = str(visit.get("mainConcern") or "")
            concern = current_concern if matching_complaints(current_concern) else historical_concern or current_concern
            next_state = state.record_answer(final_fact.covered_fact_ids)
            next_state = next_state.cover(explicit_coverage_ids(concern, text))
            next_state = replace(next_state, main_concern=concern)
            if safety.urgent:
                next_state = next_state.escalate()
                assistant_text = safety.response or ""
                next_question = None
            else:
                next_question_data, suggested_text = _select_turn_question(
                    next_state, visit["language"], ai_question, concern,
                    conversation=[*messages, patient_message],
                )
                if next_question_data is None:
                    next_state = next_state.finish()
                    assistant_text = _completion_text(visit["language"])
                    next_question = None
                else:
                    next_state = next_state.mark_asked(next_question_data["id"])
                    assistant_text = suggested_text or question_text(next_question_data, visit["language"])
                    next_question = assistant_text
        update_visit(connection, visit_id, {**updates, **_state_fields(next_state)})
    elif question is None:
        next_state = state.finish()
        update_visit(connection, visit_id, _state_fields(next_state))
        assistant_text = _completion_text(visit["language"], at_limit=True)
        next_question = None
    else:
        fact = extract_fact(question, text)
        updates = apply_fact(visit, fact, patient_message.get("id"))
        if question.get("key") == "mainConcern":
            reliable_updates, reliable_fact_ids = apply_reliable_prefilled_facts(
                {**visit, **updates}, text
            )
            updates.update(reliable_updates)
        else:
            reliable_fact_ids = ()
        derived_concern = derive_main_concern(
            [*messages, patient_message], updates.get("mainConcern", visit.get("mainConcern"))
        )
        if derived_concern != NOT_REPORTED:
            updates["mainConcern"] = extract_main_concern(derived_concern)
        covered_fact_ids = tuple(dict.fromkeys((*fact.covered_fact_ids, *reliable_fact_ids)))
        status_domain_id = question.get("fact_id", question["id"])
        next_state = state.record_answer(
            covered_fact_ids,
            unknown_question_id=status_domain_id if fact.response_status == "unknown" else None,
            uncertain_question_id=status_domain_id if fact.response_status == "uncertain" else None,
            declined_question_id=status_domain_id if fact.response_status == "declined" else None,
            denied_question_id=status_domain_id if fact.response_status == "denied" else None,
            not_relevant_question_id=status_domain_id if fact.response_status == "not_relevant" else None,
            unanswered_question_id=status_domain_id if fact.response_status == "unanswered" else None,
        )
        current_concern = updates.get("mainConcern", visit.get("mainConcern", ""))
        concern = current_concern if matching_complaints(current_concern) else historical_concern or current_concern
        next_state = replace(next_state, main_concern=concern)
        volunteered_domains = {
            domain_id
            for item in [*messages, patient_message]
            if item.get("author") in {"Patient", "Caregiver"} and isinstance(item.get("text"), str)
            for domain_id in explicit_coverage_ids(concern, item["text"])
        }
        next_state = next_state.cover(volunteered_domains)
        if current_concern != visit.get("mainConcern") and has_substantive_concern(current_concern):
            updates["notMentioned"] = _ensure_domain_fields(
                {**visit, **updates}, concern, next_state.covered_fact_ids, text
            )
        if safety.urgent:
            next_state = next_state.escalate()
            assistant_text = safety.response or ""
            next_question = None
        else:
            fallback_suggestion = adaptive_fallback_suggestion(
                next_state, concern, visit["language"]
            )
            if isinstance(ai_question, dict) and ai_question.get("action") == "controlled_fallback":
                suggestion = (
                    {**fallback_suggestion, "fallback_reason": ai_question.get("fallback_reason")}
                    if fallback_suggestion is not None else ai_question
                )
            else:
                suggestion = ai_question if ai_question is not None else fallback_suggestion
            completion_requested = isinstance(suggestion, dict) and (
                suggestion.get("action") == "complete_interview" or suggestion.get("completion") is True
            )
            if completion_requested and next_state.clinical_coverage["completion_ready"]:
                if FINAL_OPEN_QUESTION_ID not in next_state.asked_question_ids:
                    next_state = next_state.mark_asked(FINAL_OPEN_QUESTION_ID)
                    assistant_text = question_text(FINAL_OPEN_QUESTION, visit["language"])
                    next_question = assistant_text
                    logger.info("displayed_question origin=final_open_question reason=clinical_coverage_sufficient")
                else:
                    next_state = next_state.finish()
                    assistant_text = _completion_text(visit["language"])
                    next_question = None
                    logger.info("displayed_question origin=none reason=clinical_coverage_sufficient")
            else:
                next_question_data, suggested_text = _select_turn_question(
                    next_state, visit["language"], suggestion, concern,
                    conversation=[*messages, patient_message],
                )
                if next_question_data is None:
                    if next_state.clinical_coverage["completion_ready"] and FINAL_OPEN_QUESTION_ID not in next_state.asked_question_ids:
                        next_state = next_state.mark_asked(FINAL_OPEN_QUESTION_ID)
                        assistant_text = question_text(FINAL_OPEN_QUESTION, visit["language"])
                        next_question = assistant_text
                        logger.info("displayed_question origin=final_open_question reason=no_relevant_domain")
                    else:
                        next_state = next_state.finish()
                        assistant_text = _completion_text(
                            visit["language"],
                            at_limit=not next_state.clinical_coverage["completion_ready"],
                        )
                        next_question = None
                        logger.info("displayed_question origin=none reason=no_relevant_domain")
                else:
                    next_state = next_state.mark_asked(next_question_data["id"])
                    assistant_text = suggested_text or question_text(next_question_data, visit["language"])
                    next_question = assistant_text
                    _log_question_origin(
                        next_question_data, assistant_text, ai_question,
                        adaptive_fallback_suggestion(next_state, concern, visit["language"]),
                        conversation=[*messages, patient_message],
                        asked_question_ids=next_state.asked_question_ids,
                    )
        update_visit(connection, visit_id, {**updates, **_state_fields(next_state)})

    assistant_message = insert_message(connection, visit_id, "CARETAI", assistant_text)
    report = None
    if next_state.completed or next_state.stopped_for_safety:
        fresh_visit = get_visit(connection, visit_id)
        assert fresh_visit is not None
        report = save_draft_report(connection, fresh_visit, list_messages(connection, visit_id))

    fresh_visit = get_visit(connection, visit_id)
    assert fresh_visit is not None
    return {
        "visit": {
            **fresh_visit,
            "clinicalFacts": extract_clinical_facts(fresh_visit, list_messages(connection, visit_id)),
        },
        "message": patient_message,
        "assistant_message": assistant_message,
        "progress": next_state.progress,
        "next_question": next_question,
        "draft_report": report,
    }


def save_draft_report(
    connection: sqlite3.Connection,
    visit: dict[str, Any],
    messages: list[dict[str, Any]],
) -> dict[str, Any]:
    main_concern = derive_main_concern(messages, visit.get("mainConcern"))
    visit = {
        **visit,
        "mainConcern": main_concern,
        "summary": format_clinical_summary(
            extract_clinical_facts({**visit, "mainConcern": main_concern}, messages)
        ),
    }
    update_visit(
        connection,
        visit["id"],
        {"mainConcern": main_concern, "summary": visit["summary"]},
    )
    report_summary = build_draft_report(visit, messages)
    existing = next(iter(list_reports(connection, visit["id"], status="Draft")), None)
    values = {
        "report_name": "Patient-reported visit draft",
        "status": "Draft",
        "summary": report_summary,
    }
    if existing:
        report = update_report(connection, existing["id"], values)
        assert report is not None
        return report
    return insert_report(connection, {"visit_id": visit["id"], **values})

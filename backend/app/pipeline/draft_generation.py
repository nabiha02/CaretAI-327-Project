"""Source-preserving, fact-first doctor-review draft generation."""

from typing import Any

from app.pipeline.clinical_facts import extract_clinical_facts, format_clinical_summary
from app.pipeline.conversation_summary import NOT_REPORTED, derive_main_concern
from app.pipeline.fact_extraction import CORRECTION_CUE


def make_visit_summary(main_concern: str, messages: list[dict[str, Any]] | None = None) -> str:
    """Run fact extraction first, then synthesize the concise clinical summary."""
    source_messages = messages or [{"author": "Patient", "text": main_concern}]
    facts = extract_clinical_facts({"mainConcern": main_concern}, source_messages)
    return format_clinical_summary(facts)


def build_draft_report(
    visit: dict[str, Any],
    messages: list[dict[str, Any]],
    ai_evidence: dict[str, Any] | None = None,
) -> str:
    """Render fact-based summary and retain exact patient evidence separately."""
    patient_messages = [
        message for message in messages
        if message.get("author") in {"Patient", "Caregiver"}
    ]
    documented_concern = derive_main_concern(messages, visit.get("mainConcern"))
    facts = extract_clinical_facts({**visit, "mainConcern": documented_concern}, messages)
    clinical_summary = format_clinical_summary(facts)

    lines = [
        "DRAFT — PATIENT-REPORTED INFORMATION FOR DOCTOR REVIEW",
        "This is an organizational summary, not a diagnosis, prescription, or care decision.",
        "",
        "Clinical Summary (synthesized from extracted facts; verify with patient):",
        clinical_summary,
        "",
        "Extracted Clinical Facts:",
        "Reported symptoms:",
    ]
    lines.extend(f"- {item}" for item in facts.get("reportedSymptoms", []))
    if not facts.get("reportedSymptoms"):
        lines.append("- None specifically extracted")
    lines.append("Denied symptoms:")
    lines.extend(f"- {item}" for item in facts.get("deniedSymptoms", []))
    if not facts.get("deniedSymptoms"):
        lines.append("- No explicit denials recorded")
    if facts.get("uncertainSymptoms"):
        lines.append("Uncertain or conflicting symptoms:")
        lines.extend(f"- {item} (verify against source)" for item in facts["uncertainSymptoms"])
    medications = [item for item in facts.get("medications", []) if isinstance(item, dict)]
    if medications:
        lines.append("Reported medications (grouped by medicine):")
        for item in medications:
            name = item.get("name") or "Medication name not established"
            amount = f"reported amount {item['amount']}" if item.get("amount") else "amount: Unknown"
            source_ids = ", ".join(item.get("source_message_ids", [])) or "patient-confirmed review field"
            lines.append(
                f"- {name}; use: {item.get('use', 'Unknown')}; {amount}; "
                f"strength: {item.get('strength', 'Unknown')}; formulation: {item.get('formulation', 'Unknown')}; "
                f"frequency: {item.get('frequency', 'Unknown')}; response: {item.get('response', 'Unknown')}; evidence: {source_ids}"
            )
    additional = [
        item for item in facts.get("additionalInformation", [])
        if isinstance(item, dict) and not str(item.get("domain", "")).startswith("medication_")
    ]
    if additional:
        lines.append("Additional reported information:")
        lines.extend(f"- {item['label']}: {item['value']}" for item in additional)
    unknown = [
        item for item in facts.get("unknownInformation", [])
        if isinstance(item, dict) and not (medications and str(item.get("domain", "")).startswith("medication_"))
    ]
    if unknown:
        lines.extend([
            "",
            "Information Not Yet Obtained (unknown is not negative):",
        ])
        lines.extend(f"- {item['label']}: {item['value']}" for item in unknown)

    paired_history = facts.get("questionAnswerHistory", [])
    if paired_history:
        lines.extend(["", "Paired Question-and-Answer Evidence (original wording):"])
        for exchange in paired_history:
            question = exchange.get("source_question") or "No preceding assistant question recorded"
            answer = exchange.get("patient_answer", "")
            evidence = exchange.get("evidence_reference", {})
            reference = evidence.get("patient_message_id") or "message ID unavailable"
            lines.append(f"- Question: {question} | Patient answer: \"{answer}\" | Evidence: {reference}")

    lines.extend([
        "",
        "Canonical Clinical Fact Register (normalized; evidence linked):",
    ])
    for item in facts.get("facts", []):
        if not isinstance(item, dict) or str(item.get("domain", "")).startswith("medication_"):
            continue
        source_ids = item.get("source_message_ids", [])
        evidence = ", ".join(source_ids) if source_ids else "patient-confirmed review field; original transcript retained"
        category = item.get("category", "additional_information")
        status = item.get("status", "unknown")
        source_question = item.get("source_question")
        question = f"; source question: {source_question}" if source_question else ""
        lines.append(f"- [{category} | {status}] {item.get('label', 'Fact')}: {item.get('value', '')}; evidence: {evidence}{question}")
    for item in medications:
        source_ids = ", ".join(item.get("source_message_ids", [])) or "patient-confirmed review field"
        lines.append(f"- [medical_background | reported] Medication: {item.get('name') or 'Name not established'}; use: {item.get('use', 'Unknown')}; evidence: {source_ids}")

    patient_messages_by_id = {
        message.get("id"): message
        for message in patient_messages
        if isinstance(message.get("id"), str)
    }
    evidence_sections = ai_evidence.get("sections", {}) if isinstance(ai_evidence, dict) else {}
    if isinstance(evidence_sections, dict) and evidence_sections:
        lines.extend(["", "AI-organized Evidence Excerpts (original wording; verify grouping):"])
        for section, message_ids in evidence_sections.items():
            if not isinstance(message_ids, list):
                continue
            excerpts = [patient_messages_by_id[item] for item in message_ids if item in patient_messages_by_id]
            if excerpts:
                lines.append(f"- {section}:")
                lines.extend(f"  - {item['author']}: \"{item['text']}\"" for item in excerpts)

    lines.extend(["", "Original Patient Statements (evidence; unchanged):"])
    lines.extend(
        f"- {message['author']}: \"{message['text']}\""
        for message in patient_messages
    )
    corrections = [message["text"] for message in patient_messages if CORRECTION_CUE.search(message.get("text", ""))]
    if corrections:
        lines.extend(["", "Patient corrections or additions (preserve and verify):"])
        lines.extend(f"- \"{text}\"" for text in corrections)

    patient_confirmed_fields = (visit.get("review") or {}).get("patientCorrections") or {}
    if patient_confirmed_fields:
        lines.extend(["", "Patient-confirmed review fields (original transcript retained):"])
        lines.extend(f"- {label}: \"{value}\"" for label, value in patient_confirmed_fields.items())

    lines.extend(["", "Conversation Transcript (chronological; unaltered):"])
    lines.extend(f"{message['author']}: {message['text']}" for message in messages)
    lines.extend([
        "",
        "Doctor review: verify history, uncertainty, and corrections with the patient/caregiver; make all clinical decisions.",
    ])
    if derive_main_concern(messages, visit.get("mainConcern")) == NOT_REPORTED:
        lines.append("No specific Main Concern has been reported yet.")
    return "\n".join(lines)

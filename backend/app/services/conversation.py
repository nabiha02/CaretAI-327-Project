"""Compatibility exports for the rule-based pipeline used by API routes."""

from app.pipeline.draft_generation import build_draft_report, make_visit_summary
from app.pipeline.fact_extraction import is_unknown_answer
from app.pipeline.orchestration import record_patient_message, save_draft_report, start_conversation
from app.pipeline.question_selection import QUESTIONS, question_text

__all__ = [
    "QUESTIONS",
    "build_draft_report",
    "is_unknown_answer",
    "make_visit_summary",
    "question_text",
    "record_patient_message",
    "save_draft_report",
    "start_conversation",
]

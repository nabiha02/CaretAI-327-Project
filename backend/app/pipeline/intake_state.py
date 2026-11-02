"""Persisted adaptive state for the local rule-based intake."""

from dataclasses import dataclass, replace
import json
from typing import Any

from app.pipeline.conversation_summary import has_substantive_concern
from app.pipeline.clinical_question_bank import (
    completion_domain_ids,
    required_question_ids,
    domains_for_concern,
    matching_complaints,
)

MAX_QUESTIONS = 12
FALLBACK_RELEVANCE_THRESHOLD = 75


@dataclass(frozen=True)
class IntakeState:
    """Asked-question history, known fact coverage, and answered count."""

    answered: int = 0
    asked_question_ids: tuple[str, ...] = ()
    covered_fact_ids: frozenset[str] = frozenset()
    unknown_domain_ids: frozenset[str] = frozenset()
    uncertain_domain_ids: frozenset[str] = frozenset()
    declined_domain_ids: frozenset[str] = frozenset()
    denied_domain_ids: frozenset[str] = frozenset()
    not_relevant_domain_ids: frozenset[str] = frozenset()
    unanswered_domain_ids: frozenset[str] = frozenset()
    completed: bool = False
    stopped_for_safety: bool = False
    main_concern: str = ""

    @classmethod
    def from_visit(cls, visit: dict[str, Any], stored: Any = None) -> "IntakeState":
        """Load state from visit data and SQLite columns, upgrading old step-only rows."""
        persisted = dict(stored) if stored is not None else {}
        try:
            answered = max(0, int(persisted.get("intake_step", visit.get("intake_step", 0))))
        except (TypeError, ValueError):
            answered = 0

        def read_ids(name: str) -> list[str]:
            value = persisted.get(name, visit.get(name, []))
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except (TypeError, ValueError):
                    value = []
            return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []

        asked = read_ids("askedQuestionIds")
        covered = set(read_ids("coveredFactIds"))
        if not asked and answered:
            # Earlier local builds used six fixed prompts and persisted only a step.
            from app.pipeline.question_selection import QUESTIONS

            legacy_questions = QUESTIONS[:min(answered, 6)]
            asked = [question["id"] for question in legacy_questions]
            recorded = {
                item.get("label"): item.get("value")
                for item in (visit.get("notMentioned") or [])
                if isinstance(item, dict)
            }
            unknown_values = {"Not yet asked", "Patient/caregiver said they do not know"}
            covered.update(
                question["fact_id"]
                for question in legacy_questions
                if recorded.get(question["label"]) not in unknown_values
            )
        if has_substantive_concern(str(visit.get("mainConcern") or "")):
            covered.add("main_concern")
        else:
            covered.discard("main_concern")

        # Preserve the distinction between unknown, declined, and unanswered responses.
        from app.pipeline.question_selection import QUESTION_BY_ID
        details = [item for item in (visit.get("notMentioned") or []) if isinstance(item, dict)]
        status_by_id = {
            str(item.get("question_id")): str(item.get("status", "" )).casefold()
            for item in details if isinstance(item.get("question_id"), str)
        }
        value_by_id = {
            str(item.get("question_id")): str(item.get("value", "")).casefold()
            for item in details if isinstance(item.get("question_id"), str)
        }
        label_values = {
            str(item.get("label", "")): str(item.get("value", "")).casefold()
            for item in details
        }
        unknown_values = {
            "patient/caregiver said they do not know", "unknown",
            "not reported", "not provided",
        }
        uncertain_values = {"not sure", "unsure", "uncertain"}
        unknown_ids: set[str] = set()
        uncertain_ids: set[str] = set()
        declined_ids: set[str] = set()
        denied_ids: set[str] = set()
        not_relevant_ids: set[str] = set()
        unanswered_ids: set[str] = set()
        for question_id in asked:
            question = QUESTION_BY_ID.get(question_id)
            status_domain_id = question.get("fact_id", question_id) if question else question_id
            status = status_by_id.get(question_id, "")
            value = value_by_id.get(question_id, "")
            if not status and question:
                value = label_values.get(question["label"], value)
            if status == "unknown" or (not status and value in unknown_values):
                unknown_ids.add(status_domain_id)
            elif status == "uncertain" or (not status and value in uncertain_values):
                uncertain_ids.add(status_domain_id)
            elif status == "declined" or "prefer not" in value or "declined" in value:
                declined_ids.add(status_domain_id)
            elif status == "denied":
                denied_ids.add(status_domain_id)
            elif status == "not_relevant":
                not_relevant_ids.add(status_domain_id)
            elif status == "unanswered":
                unanswered_ids.add(status_domain_id)

        # A valid active state has one unanswered prompt at the end of its asked list.
        answered = min(answered, len(asked)) if asked else 0
        completed = bool(persisted.get("completed", False))
        stopped = bool(persisted.get("safetyEscalated", False))
        return cls(
            answered=answered,
            asked_question_ids=tuple(asked),
            covered_fact_ids=frozenset(covered),
            unknown_domain_ids=frozenset(unknown_ids),
            uncertain_domain_ids=frozenset(uncertain_ids),
            declined_domain_ids=frozenset(declined_ids),
            denied_domain_ids=frozenset(denied_ids),
            not_relevant_domain_ids=frozenset(not_relevant_ids),
            unanswered_domain_ids=frozenset(unanswered_ids),
            completed=completed,
            stopped_for_safety=stopped,
            main_concern=str(visit.get("mainConcern") or ""),
        )

    @property
    def pending_question_id(self) -> str | None:
        if self.answered < len(self.asked_question_ids):
            return self.asked_question_ids[self.answered]
        return None

    @property
    def missing_required_facts(self) -> frozenset[str]:
        """Compatibility field; the adaptive interview has no mandatory checklist."""
        return frozenset()

    @property
    def should_complete(self) -> bool:
        return self.completed or self.stopped_for_safety

    @property
    def clinical_coverage(self) -> dict[str, Any]:
        """Current domain coverage; explored unknowns remain distinct from negatives."""
        if matching_complaints(self.main_concern):
            domains = domains_for_concern(self.main_concern)
            completion_ids = required_question_ids(self.main_concern, self.unanswered_domain_ids)
        else:
            from app.pipeline.question_selection import QUESTION_BY_ID

            completion_ids = required_question_ids(self.main_concern, self.unanswered_domain_ids)
            domains = [
                {"id": question_id, "label": QUESTION_BY_ID[question_id]["label"]}
                for question_id in completion_ids
            ]

        statuses = {
            domain["id"]: (
                "covered" if domain.get("fact_id", domain["id"]) in self.covered_fact_ids
                else "unknown" if domain.get("fact_id", domain["id"]) in self.unknown_domain_ids
                else "uncertain" if domain.get("fact_id", domain["id"]) in self.uncertain_domain_ids
                else "declined" if domain.get("fact_id", domain["id"]) in self.declined_domain_ids
                else "denied" if domain.get("fact_id", domain["id"]) in self.denied_domain_ids
                else "not_relevant" if domain.get("fact_id", domain["id"]) in self.not_relevant_domain_ids
                else "unanswered" if domain.get("fact_id", domain["id"]) in self.unanswered_domain_ids
                else "not_covered"
            )
            for domain in domains
        }
        explored = sum(status in {"covered", "unknown", "uncertain", "declined", "denied", "not_relevant"} for status in statuses.values())
        core_explored = all(
            statuses.get(domain_id) in {"covered", "unknown", "uncertain", "declined", "denied", "not_relevant"}
            for domain_id in completion_ids
        )
        has_concern = "main_concern" in self.covered_fact_ids and has_substantive_concern(self.main_concern)
        detail_statuses = {}
        for domain_id, status in statuses.items():
            if status == "covered":
                detail_statuses[domain_id] = "denied" if domain_id in self.denied_domain_ids else "answered"
            elif status == "unknown":
                detail_statuses[domain_id] = "unknown"
            elif status == "uncertain":
                detail_statuses[domain_id] = "uncertain"
            elif status == "declined":
                detail_statuses[domain_id] = "patient_declined"
            elif status == "not_relevant":
                detail_statuses[domain_id] = "not_relevant"
            elif status == "unanswered":
                detail_statuses[domain_id] = "clarification_required"
            elif domain_id in self.asked_question_ids:
                detail_statuses[domain_id] = "asked"
            else:
                detail_statuses[domain_id] = "not_assessed"
        return {
            "explored": explored,
            "relevant": len(statuses),
            "completion_ready": core_explored and has_concern,
            "domains": statuses,
            "clinical_domains": detail_statuses,
            "core_domains": list(completion_ids),
        }

    @property
    def progress(self) -> dict[str, Any]:
        coverage = self.clinical_coverage
        if self.stopped_for_safety:
            status, reason = "escalated", "safety_escalation"
        elif self.completed and coverage["completion_ready"]:
            status, reason = "completed", "clinical_coverage"
        elif self.completed:
            status, reason = "incomplete", "incomplete_assessment"
        else:
            status, reason = "collecting", None
        workflow_percent = 100 if self.stopped_for_safety or (
            self.completed and coverage["completion_ready"]
        ) else (
            round(coverage["explored"] / coverage["relevant"] * 100)
            if coverage["relevant"] else 0
        )
        return {
            "answered": self.answered,
            "asked": len(self.asked_question_ids),
            "status": status,
            "completion_reason": reason,
            "completed": self.completed,
            "stopped_for_safety": self.stopped_for_safety,
            "workflow_percent": workflow_percent,
            "coverage": coverage,
        }

    def mark_asked(self, question_id: str) -> "IntakeState":
        if question_id in self.asked_question_ids:
            return self
        return replace(self, asked_question_ids=(*self.asked_question_ids, question_id))

    def record_answer(
        self,
        covered_fact_ids: tuple[str, ...] = (),
        unknown_question_id: str | None = None,
        declined_question_id: str | None = None,
        unanswered_question_id: str | None = None,
        uncertain_question_id: str | None = None,
        denied_question_id: str | None = None,
        not_relevant_question_id: str | None = None,
    ) -> "IntakeState":
        newly_covered = frozenset(covered_fact_ids)
        covered = self.covered_fact_ids.union(newly_covered)
        # A targeted follow-up can resolve a previously unanswered compound domain.
        unknown = self.unknown_domain_ids.difference(newly_covered)
        uncertain = self.uncertain_domain_ids.difference(newly_covered)
        declined = self.declined_domain_ids.difference(newly_covered)
        denied = self.denied_domain_ids.difference(newly_covered)
        not_relevant = self.not_relevant_domain_ids.difference(newly_covered)
        unanswered = self.unanswered_domain_ids.difference(newly_covered)
        if unknown_question_id:
            unknown = unknown.union({unknown_question_id})
        if uncertain_question_id:
            uncertain = uncertain.union({uncertain_question_id})
        if declined_question_id:
            declined = declined.union({declined_question_id})
        if denied_question_id:
            denied = denied.union({denied_question_id})
        if not_relevant_question_id:
            not_relevant = not_relevant.union({not_relevant_question_id})
        if unanswered_question_id:
            unanswered = unanswered.union({unanswered_question_id})
        return replace(
            self,
            answered=self.answered + 1,
            covered_fact_ids=frozenset(covered),
            unknown_domain_ids=frozenset(unknown),
            uncertain_domain_ids=frozenset(uncertain),
            declined_domain_ids=frozenset(declined),
            denied_domain_ids=frozenset(denied),
            not_relevant_domain_ids=frozenset(not_relevant),
            unanswered_domain_ids=frozenset(unanswered),
        )

    def cover(self, covered_fact_ids: set[str] | tuple[str, ...]) -> "IntakeState":
        return replace(self, covered_fact_ids=self.covered_fact_ids.union(covered_fact_ids))

    def finish(self) -> "IntakeState":
        return replace(self, completed=True)

    def escalate(self) -> "IntakeState":
        return replace(self, completed=True, stopped_for_safety=True)

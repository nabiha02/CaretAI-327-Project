"""Semantic question-history helpers shared by AI validation and orchestration."""

from __future__ import annotations

import re
from typing import Any


_SEMANTIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("location", re.compile(r"\b(?:where|which (?:side|area|part|region|location|quadrant|spot)|what part|exact(?:ly)? where|location|located|region|area|side of (?:the )?(?:abdomen|stomach|head|chest)|point to|locali[sz]ed)\b", re.I)),
    ("swallowing", re.compile(r"\b(?:swallow(?:ing)?|difficulty (?:with )?swallow(?:ing)?|painful swallow(?:ing)?)\b", re.I)),
    ("onset_duration", re.compile(r"\b(?:when did .* (?:begin|start)|when .* (?:begin|start)|how long|since when|onset|duration|began|started|first notice|first feel)\b", re.I)),
    ("episode_duration", re.compile(r"\b(?:each episode|episode duration|how long (?:does|did) (?:each|the) episode|how long does .* last each time|lasts? (?:for )?\d+\s*(?:minutes?|hours?) per episode)\b", re.I)),
    ("severity", re.compile(r"\b(?:severity|severe|mild|moderate|intensity|intense|how bad|how much does it hurt|rate (?:the )?(?:pain|discomfort)|out of ten|\d+\s*/\s*10|\d+\s+out of 10)\b", re.I)),
    ("character", re.compile(r"\b(?:what does .* feel like|describe .* (?:pain|discomfort|cough)|character|quality|sharp|dull|throbb|cramp|burning|pressure-like|aching|dry or productive|mucus|phlegm)\b", re.I)),
    ("frequency_pattern", re.compile(r"\b(?:how often|frequency|frequently|constant|intermittent|comes and goes|how many times|each episode|pattern)\b", re.I)),
    ("progression", re.compile(r"\b(?:getting worse|improving|getting better|changed since|change over time|stayed the same|better or worse|how has .* changed)\b", re.I)),
    ("prior_episodes", re.compile(r"\b(?:have you (?:had|experienced) .* before|previous (?:episode|episodes|attack|attacks)|similar (?:episode|episodes|pain|headache|cough|discomfort) before|in the past)\b", re.I)),
    ("associated_symptoms", re.compile(r"\b(?:other symptoms|other (?:digestive )?symptoms|associated symptoms|along with|occurred with|together with|any other symptoms?|nausea|vomiting|diarrh(?:ea|oea)|constipation)\b", re.I)),
    ("warning_signs", re.compile(r"\b(?:warning signs?|red flags?)\b", re.I)),
    ("aggravating_factors", re.compile(r"\b(?:make .* worse|makes .* worse|worsen|worse with|trigger|bring .* on|aggravat)\b", re.I)),
    ("relieving_factors", re.compile(r"\b(?:make .* better|makes .* better|better with|reliev|ease|improv)\b", re.I)),
    ("daily_impact", re.compile(r"\b(?:affect(?:ing)?|impact|daily activities|sleep|eating|work or study|usual activities)\b", re.I)),
    ("hydration", re.compile(r"\b(?:drink(?:ing)? fluids?|fluid intake|urinate|urination|urine output|dehydrat(?:ed|ion))\b", re.I)),
    ("travel_exposure", re.compile(r"\b(?:travel|trips?|expos(?:ure|ed))\b", re.I)),
    ("sick_contacts", re.compile(r"\b(?:sick contacts?|anyone.*(?:sick|ill|unwell)|family.*(?:sick|ill|unwell))\b", re.I)),
    ("medications", re.compile(r"\b(?:medications?|medicines?|drugs?|taking (?:anything|medicine)|dose)\b", re.I)),
    ("allergies", re.compile(r"\b(?:allerg(?:y|ies)|sensitivities|reaction to)\b", re.I)),
    ("medical_history", re.compile(r"\b(?:health condition|medical history|health history|past conditions?)\b", re.I)),
    ("temperature", re.compile(r"\b(?:temperature|fever reading|degrees? (?:c|f))\b", re.I)),
)

_TOPIC_DOMAINS: dict[str, frozenset[str]] = {
    "main_concern": frozenset({"main_concern"}),
    "onset": frozenset({"onset_duration"}),
    "pattern": frozenset({"frequency_pattern", "progression"}),
    "severity": frozenset({"severity"}),
    "daily_impact": frozenset({"daily_impact"}),
    "other_details": frozenset({"associated_symptoms"}),
    "medications": frozenset({"medications"}),
    "allergies": frozenset({"allergies"}),
    "course": frozenset({"progression"}),
    "prior_episode": frozenset({"prior_episodes"}),
    "health_history": frozenset({"medical_history"}),
    "throat_swallowing": frozenset({"swallowing"}),
    "throat_onset": frozenset({"onset_duration"}),
    "throat_associated": frozenset({"associated_symptoms"}),
    "throat_severity": frozenset({"severity"}),
    "throat_previous": frozenset({"prior_episodes"}),
    "fever_onset": frozenset({"onset_duration"}),
    "fever_temperature": frozenset({"temperature", "severity"}),
    "fever_associated": frozenset({"associated_symptoms"}),
    "fever_neurologic_warning": frozenset({"warning_signs"}),
    "fever_neurologic_clarification": frozenset({"warning_signs"}),
    "fever_hydration": frozenset({"hydration"}),
    "fever_impact": frozenset({"daily_impact"}),
    "fever_exposure": frozenset({"travel_exposure"}),
    "fever_contacts": frozenset({"sick_contacts"}),
    "fever_pattern": frozenset({"frequency_pattern", "progression"}),
    "fever_treatment": frozenset({"medications", "response"}),
    "headache_onset": frozenset({"onset_duration"}),
    "headache_location": frozenset({"location"}),
    "headache_character": frozenset({"character"}),
    "headache_severity": frozenset({"severity"}),
    "headache_impact": frozenset({"daily_impact"}),
    "headache_associated": frozenset({"associated_symptoms"}),
    "headache_visual": frozenset({"visual_symptoms"}),
    "headache_triggers": frozenset({"aggravating_factors", "relieving_factors"}),
    "headache_previous": frozenset({"prior_episodes"}),
    "headache_warning_signs": frozenset({"warning_signs"}),
    "abdominal_onset": frozenset({"onset_duration"}),
    "abdominal_location": frozenset({"location"}),
    "abdominal_severity": frozenset({"severity"}),
    "abdominal_character": frozenset({"character"}),
    "abdominal_pattern": frozenset({"frequency_pattern"}),
    "abdominal_duration": frozenset({"episode_duration"}),
    "abdominal_associated": frozenset({"associated_symptoms"}),
    "abdominal_urinary": frozenset({"urinary_symptoms"}),
    "abdominal_radiation": frozenset({"radiation"}),
    "abdominal_eating": frozenset({"meal_relationship"}),
    "abdominal_warning_signs": frozenset({"warning_signs"}),
    "cough_onset": frozenset({"onset_duration"}),
    "cough_character": frozenset({"character", "frequency_pattern"}),
    "cough_breathing": frozenset({"breathing_symptoms"}),
    "cough_associated": frozenset({"associated_symptoms"}),
    "cough_warning_signs": frozenset({"warning_signs"}),
    "cough_impact": frozenset({"daily_impact"}),
    "cough_exposure": frozenset({"exposure_history"}),
    "chest_onset": frozenset({"onset_duration"}),
    "chest_warning_signs": frozenset({"warning_signs"}),
    "chest_character": frozenset({"character", "aggravating_factors", "relieving_factors"}),
    "chest_associated": frozenset({"associated_symptoms"}),
    "chest_activity": frozenset({"activity_relationship"}),
    "chest_severity": frozenset({"severity", "daily_impact"}),
    "mental_onset": frozenset({"onset_duration"}),
    "mental_feelings": frozenset({"mental_health_concern"}),
    "mental_function": frozenset({"daily_impact"}),
    "mental_support": frozenset({"support_context"}),
    "mental_previous_care": frozenset({"prior_episodes", "prior_care"}),
    "mental_safety": frozenset({"warning_signs"}),
    "common_medical_history": frozenset({"medical_history"}),
    "common_medications": frozenset({"medications"}),
    "common_allergies": frozenset({"allergies"}),
}


def question_semantic_domains(question: str, topic_id: str | None = None) -> set[str]:
    """Classify the information requested; use topic IDs only for terse wording."""
    # Prefer what the wording actually asks; topic IDs only disambiguate terse prompts.
    wording_domains = {domain for domain, pattern in _SEMANTIC_PATTERNS if pattern.search(question)}
    return wording_domains or set(_TOPIC_DOMAINS.get(topic_id or "", ()))


def _normalized_question(question: str) -> str:
    return " ".join(question.casefold().split()).rstrip("?؟.! ")


def _unknown_answer(answer: Any) -> bool:
    if not isinstance(answer, str):
        return False
    normalized = " ".join(answer.casefold().split()).strip(" .,!?:;؟")
    return normalized in {
        "i don't know", "i do not know", "don't know", "do not know", "not sure",
        "unsure", "unknown", "not provided", "not reported", "not mentioned", "idk",
    } or bool(re.search(
        r"\b(?:i'?m not sure|i am not sure|not sure|unsure|uncertain|i don't know|i do not know|maybe|possibly|perhaps|could be|might be|unclear)\b",
        normalized,
        re.I,
    ))


def is_semantic_duplicate(
    question: str,
    topic_id: str | None,
    history: list[dict[str, Any]],
    *,
    reason: str = "",
) -> bool:
    """Reject paraphrases of already explored domains, except explicit clarification of unknowns."""
    normalized = _normalized_question(question)
    domains = question_semantic_domains(question, topic_id)
    asks_for_clarification = bool(re.search(r"\b(?:clarif(?:y|ication)|confirm|unclear|ambiguous)\b", reason, re.I))
    for previous in history:
        previous_text = previous.get("question")
        if not isinstance(previous_text, str):
            continue
        same_text = normalized == _normalized_question(previous_text)
        previous_domains = question_semantic_domains(previous_text, previous.get("question_id"))
        if not same_text and not (domains and previous_domains and domains <= previous_domains):
            continue
        if asks_for_clarification and _unknown_answer(previous.get("answer")):
            continue
        if topic_id == "fever_neurologic_clarification" and previous.get("question_id") == "fever_neurologic_warning":
            continue
        return True
    return False


def build_question_history(
    conversation: list[dict[str, Any]],
    asked_question_ids: list[str] | tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Pair persisted question IDs with their original assistant wording and patient replies."""
    ids = list(asked_question_ids)
    history: list[dict[str, Any]] = []
    pending: dict[str, Any] | None = None
    question_index = 0
    for message in conversation:
        author = message.get("author")
        text = message.get("text")
        if not isinstance(text, str):
            continue
        if author == "CARETAI" and text.count("?") + text.count("؟") == 1:
            if pending is not None:
                history.append(pending)
            question_id = ids[question_index] if question_index < len(ids) else None
            question_index += 1
            pending = {"question_id": question_id, "question": text, "answer": None}
        elif author in {"Patient", "Caregiver"} and pending is not None:
            prior = pending.get("answer")
            pending["answer"] = f"{prior}\n{text}" if isinstance(prior, str) else text
    if pending is not None:
        history.append(pending)
    return history

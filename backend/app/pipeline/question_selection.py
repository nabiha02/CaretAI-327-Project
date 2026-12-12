"""Rule-based question catalog and adaptive non-repeating selection."""

from app.pipeline.clinical_question_bank import (
    all_question_domains,
    completion_domain_ids,
    required_question_ids,
    domains_for_concern,
    matching_complaints,
)
from app.pipeline.intake_state import FALLBACK_RELEVANCE_THRESHOLD, MAX_QUESTIONS, IntakeState


FINAL_OPEN_QUESTION_ID = "final_open_question"
FINAL_OPEN_QUESTION: dict[str, str] = {
    "id": FINAL_OPEN_QUESTION_ID,
    "key": "additional_information",
    "fact_id": FINAL_OPEN_QUESTION_ID,
    "label": "Additional information",
    "en": "Thank you for your patience. Is there anything else about your condition or symptoms that you would like to tell us?",
    "bn": "আপনার ধৈর্যের জন্য ধন্যবাদ। আপনার অবস্থা বা উপসর্গ সম্পর্কে আর কিছু কি আমাদের জানাতে চান?",
}

MAIN_CONCERN_QUESTION: dict[str, str] = {
    "id": "main_concern",
    "key": "mainConcern",
    "fact_id": "main_concern",
    "label": "Main concern",
    "en": "What would you like the doctor to help with today?",
    "bn": "আজ কী সমস্যার জন্য আপনি ডাক্তারের সাহায্য চান?",
}

QUESTIONS: list[dict[str, str]] = [
    {
        "id": "onset",
        "key": "onset",
        "fact_id": "onset",
        "label": "Onset",
        "en": "When did this concern begin?",
        "bn": "এই সমস্যাটি কবে শুরু হয়েছে?",
    },
    {
        "id": "pattern",
        "key": "pattern",
        "fact_id": "pattern",
        "label": "Frequency and pattern",
        "en": "How often does it happen? Does anything seem to make it better or worse?",
        "bn": "এটি কত ঘন ঘন হচ্ছে? কোনো কিছুতে বাড়ে বা কমে বলে মনে হয় কি?",
    },
    {
        "id": "daily_impact",
        "key": "daily_impact",
        "fact_id": "daily_impact",
        "label": "Daily impact",
        "en": "How is it affecting daily activities, sleep, or eating?",
        "bn": "এটি দৈনন্দিন কাজ, ঘুম বা খাওয়ায় কী প্রভাব ফেলছে?",
    },
    {
        "id": "other_details",
        "key": "other_details",
        "fact_id": "other_details",
        "label": "Other symptoms or details",
        "en": "Are there any other symptoms or details you think the doctor should know?",
        "bn": "আর কোনো লক্ষণ বা তথ্য আছে যা ডাক্তারকে জানানো দরকার?",
    },
    {
        "id": "medications",
        "key": "medications",
        "fact_id": "medications",
        "label": "Current medicines",
        "en": "What medicines do you currently take, if any? If you are unsure, say so; please do not change medicines based on this chat.",
        "bn": "রোগী বর্তমানে কোনো ওষুধ খাচ্ছেন কি? নিশ্চিত না হলে বলুন—এই কথোপকথনের ভিত্তিতে ওষুধ পরিবর্তন করবেন না।",
    },
    {
        "id": "allergies",
        "key": "allergies",
        "fact_id": "allergies",
        "label": "Known allergies",
        "en": "Are there known allergies or sensitivities the doctor should know about? If unsure, say so.",
        "bn": "ডাক্তারের জানার মতো কোনো পরিচিত অ্যালার্জি বা সংবেদনশীলতা আছে কি? নিশ্চিত না হলে সেটিও বলুন।",
    },
    {
        "id": "course",
        "key": "course",
        "fact_id": "course",
        "label": "Change over time",
        "en": "Since it began, has this concern improved, worsened, or stayed about the same?",
        "bn": "শুরু হওয়ার পর থেকে সমস্যাটি কি কমেছে, বেড়েছে, নাকি প্রায় একই আছে?",
    },
    {
        "id": "severity",
        "key": "severity",
        "fact_id": "severity",
        "label": "Symptom severity",
        "en": "How severe does this concern feel at its worst?",
        "bn": "সবচেয়ে বেশি হলে সমস্যাটি কতটা তীব্র মনে হয়?",
    },
    {
        "id": "prior_episode",
        "key": "prior_episode",
        "fact_id": "prior_episode",
        "label": "Similar episodes",
        "en": "Have you experienced this same concern before?",
        "bn": "রোগীর কি আগে একই ধরনের সমস্যা হয়েছে?",
    },
    {
        "id": "health_history",
        "key": "health_history",
        "fact_id": "health_history",
        "label": "Relevant health history",
        "en": "Is there any relevant health condition or history the doctor should know about?",
        "bn": "ডাক্তারের জানার মতো কোনো প্রাসঙ্গিক স্বাস্থ্যসমস্যা বা ইতিহাস আছে কি?",
    },
    {
        "id": "care_so_far",
        "key": "care_so_far",
        "fact_id": "care_so_far",
        "label": "Steps taken so far",
        "en": "What, if anything, have you tried or done so far for this concern?",
        "bn": "এই সমস্যার জন্য রোগী এখন পর্যন্ত কী করেছেন বা চেষ্টা করেছেন?",
    },
    {
        "id": "patient_priority",
        "key": "patient_priority",
        "fact_id": "patient_priority",
        "label": "Patient priority",
        "en": "What is the most important thing you want the doctor to understand?",
        "bn": "রোগী ডাক্তারের কাছে কোন বিষয়টি সবচেয়ে গুরুত্বপূর্ণভাবে তুলে ধরতে চান?",
    },
]

REQUIRED_FACT_IDS = frozenset()
QUESTION_BY_ID = {question["id"]: question for question in QUESTIONS}
QUESTION_BY_ID[MAIN_CONCERN_QUESTION["id"]] = MAIN_CONCERN_QUESTION
QUESTION_BY_ID[FINAL_OPEN_QUESTION_ID] = FINAL_OPEN_QUESTION
for _domain in all_question_domains():
    QUESTION_BY_ID[_domain["id"]] = {
        **_domain,
        "fact_id": _domain["id"],
        "id": _domain["id"],
        "en": _domain["en"],
        "bn": _domain["bn"],
    }


def question_text(question: dict[str, str], language: str) -> str:
    return question["bn"] if language == "বাংলা" else question["en"]


def eligible_questions(
    state: IntakeState,
    main_concern: str = "",
) -> list[dict[str, str]]:
    """Return complaint-specific domain candidates, not a fixed questionnaire."""
    if state.should_complete:
        return []
    candidates = domains_for_concern(main_concern) if matching_complaints(main_concern) else QUESTIONS
    eligible: list[dict[str, str]] = []
    for item in candidates:
        question_id = item["id"]
        fact_id = item.get("fact_id", question_id)
        if question_id == "fever_neurologic_clarification" and "fever_neurologic_warning" not in state.unanswered_domain_ids:
            continue
        if question_id in state.asked_question_ids or question_id in state.covered_fact_ids:
            continue
        if fact_id in state.covered_fact_ids:
            continue
        eligible.append({
            **item,
            "id": question_id,
            "fact_id": fact_id,
            "key": item.get("key", question_id),
            "label": item["label"],
            "en": item["en"],
            "bn": item["bn"],
        })
    return eligible


def adaptive_fallback_suggestion(
    state: IntakeState,
    main_concern: str,
    language: str,
) -> dict[str, str] | None:
    """Choose the highest-priority relevant bank topic when CraftX is unavailable."""
    eligible = eligible_questions(state, main_concern)
    coverage = state.clinical_coverage
    if coverage["completion_ready"]:
        eligible = [item for item in eligible if item.get("priority", 0) >= FALLBACK_RELEVANCE_THRESHOLD]
        if not eligible:
            return {
                "action": "complete_interview",
                "completion": True,
                "reason": "Required complaint and background domains are explored; no higher-priority follow-up remains.",
                "coverage": coverage["domains"],
            }
    else:
        required_ids = set(required_question_ids(main_concern, state.unanswered_domain_ids))
        allow_alternative = len((state.unknown_domain_ids | state.uncertain_domain_ids) & required_ids) >= 3
        eligible = [
            item for item in eligible
            if item["id"] in required_ids
            or (allow_alternative and item.get("priority", 0) >= FALLBACK_RELEVANCE_THRESHOLD)
        ]
    if not eligible:
        return None
    question = eligible[0]
    return {
        "action": "ask_question",
        "question_id": question["id"],
        "topic": question["id"],
        "question": question["bn"] if language == "বাংলা" else question["en"],
        "reason": "This is the highest-priority relevant uncovered domain.",
        "completion": False,
        "coverage": coverage["domains"],
    }


def select_next_question(
    state: IntakeState,
    preferred_id: str | None = None,
    main_concern: str = "",
) -> dict[str, str] | None:
    """Choose a valid preferred bank topic or the highest-priority fallback."""
    eligible = eligible_questions(state, main_concern)
    if not eligible:
        return None
    if preferred_id:
        preferred = next((item for item in eligible if item["id"] == preferred_id), None)
        if preferred is not None:
            return preferred
    return eligible[0]

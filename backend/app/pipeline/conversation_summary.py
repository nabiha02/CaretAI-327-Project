"""Conversation-level concern selection and source-grounded narrative fallback."""

import re
from typing import Any

NOT_REPORTED = "Not yet reported"

_GREETING_ONLY = re.compile(
    r"^(?:hi|hello|hey|good morning|good afternoon|good evening|"
    r"how are you|thanks|thank you|ok|okay|yes)[\s!,.?]*$",
    re.IGNORECASE,
)
_GREETING_PREFIX = re.compile(
    r"^(?:hi|hello|hey|good morning|good afternoon|good evening)[\s,!.;:—-]+",
    re.IGNORECASE,
)
_SYMPTOM_CUE = re.compile(
    r"\b(?:fever|pain|ache|headache|migraine|cough|cold|rash|itch(?:ing)?|"
    r"breath(?:ing)?|shortness of breath|nausea|nauseated|vomit(?:ing)?|"
    r"diarrh(?:ea|oea)|stomachache|stomach|abdominal|chest|eye|dizz(?:y|iness)|swelling|"
    r"bleeding|seizure|weakness|sore throat|chills|allerg(?:y|ies))\b|"
    r"(জ্বর|ব্যথা|কাশি|শ্বাসকষ্ট|মাথাব্যথা|বমি|ডায়রিয়া|ডায়রিয়া|ফোলা|রক্তপাত|চুলকানি)",
    re.IGNORECASE,
)
_PLACEHOLDERS = {
    "",
    "hi",
    "hello",
    "hey",
    "not yet reported",
    "not provided yet",
    "not provided",
    "not reported",
    "not mentioned",
    "unknown",
    "not sure",
    "unsure",
    "i don't know",
    "i do not know",
    "don't know",
    "do not know",
    "idk",
    "nothing",
    "none",
}


def clean_greeting_prefix(text: str) -> str:
    """Remove a greeting only when it prefixes a substantive statement."""
    return _GREETING_PREFIX.sub("", text.strip(), count=1).strip()


def is_nonclinical_greeting(text: str) -> bool:
    """Recognize greeting/small-talk-only utterances, not symptoms after a greeting."""
    normalized = " ".join(text.strip().casefold().split())
    return bool(_GREETING_ONLY.fullmatch(normalized))


def has_substantive_concern(text: str) -> bool:
    """Reject greetings and explicit unknowns; retain other patient wording verbatim."""
    candidate = clean_greeting_prefix(text)
    normalized = " ".join(candidate.casefold().split()).strip(" .,!؟?")
    return normalized not in _PLACEHOLDERS and not is_nonclinical_greeting(candidate)


_MAIN_CONCERN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Sore throat", re.compile(r"\b(?:sore throat|throat (?:pain|ache|hurts?|is sore|is hurting|has been hurting)|pain in (?:my |the )?throat)\b|গলা(?:র|য়|য়)?\s*ব্যথা", re.I)),
    ("Eye pain", re.compile(r"\b(?:eye pain|pain in (?:my |the )?(?:(?:left|right|both) )?eye|(?:my |the )?eye (?:hurts?|is aching)|ocular pain|eyeache)\b", re.I)),
    ("Abdominal pain", re.compile(r"\b(?:abdominal (?:pain|discomfort)|stomachache|stomach ache|stomach pain|belly pain|(?:my|the) stomach (?:hurts?|has been hurting)|(?:my|the) belly (?:hurts?|has been hurting))\b", re.I)),
    ("Headache", re.compile(r"\b(?:headaches?|head\s+aches?|migraine|head pain|(?:my|the) head hurts?)\b", re.I)),
    ("Cough", re.compile(r"\b(?:cough|coughing)\b", re.I)),
    ("Chest pain", re.compile(r"\b(?:chest pain|chest pressure|chest discomfort|chest tightness|(?:my|the) chest hurts?|pain in (?:my|the) chest)\b", re.I)),
    ("Anxiety symptoms", re.compile(r"\b(?:anxiety|anxious|panic attack|panic symptoms?)\b", re.I)),
    ("Fever", re.compile(r"\b(?:fever|feverish|high temperature)\b", re.I)),
    ("Breathing difficulty", re.compile(r"\b(?:shortness of breath|difficulty breathing|trouble breathing|breathing difficulty|can't breathe|cannot breathe)\b", re.I)),
    ("Nausea", re.compile(r"\b(?:nausea|nauseated)\b", re.I)),
    ("Vomiting", re.compile(r"\b(?:vomiting|vomit|throwing up)\b", re.I)),
    ("Diarrhea", re.compile(r"\bdiarrh(?:ea|oea)\b", re.I)),
    ("Rash", re.compile(r"\brash\b", re.I)),
)
_NEGATED_CONCERN = re.compile(
    r"\b(?:no|not|never|without|don't|do not|doesn't|does not|isn't|is not|haven't|have not|hasn't|has not)"
    r"(?:\s+(?:have|having|feel|feeling|experience|experiencing|any|a|an|the|my)){0,5}\s*$",
    re.I,
)


def extract_main_concern(text: str) -> str:
    """Name the first positive complaint when recognizable; otherwise retain patient wording."""
    candidate = clean_greeting_prefix(text)
    if not has_substantive_concern(candidate):
        return NOT_REPORTED
    matches: list[tuple[int, str]] = []
    for label, pattern in _MAIN_CONCERN_PATTERNS:
        for match in pattern.finditer(candidate):
            clause_start = max((candidate.rfind(mark, 0, match.start()) for mark in ".!?;"), default=-1) + 1
            prefix = candidate[clause_start:match.start()]
            positive_pivot = re.search(r"\b(?:but|however|although)\b", prefix, re.I)
            if positive_pivot:
                prefix = prefix[positive_pivot.end():]
            if not _NEGATED_CONCERN.search(prefix):
                matches.append((match.start(), label))
                break
    if matches:
        return min(matches, key=lambda item: item[0])[1]
    return candidate


def derive_main_concern(
    messages: list[dict[str, Any]],
    current: str | None = None,
) -> str:
    """Prefer the first symptom-bearing patient statement and ignore greeting-only turns."""
    if isinstance(current, str) and has_substantive_concern(current):
        return clean_greeting_prefix(current)

    patient_messages = [
        message for message in messages
        if message.get("author") in {"Patient", "Caregiver"}
        and isinstance(message.get("text"), str)
    ]
    for message in patient_messages:
        statement = clean_greeting_prefix(message["text"])
        if has_substantive_concern(statement) and _SYMPTOM_CUE.search(statement):
            return statement

    for message in patient_messages:
        statement = clean_greeting_prefix(message["text"])
        if has_substantive_concern(statement):
            return statement
    return NOT_REPORTED


def _context_clause(question: str, author: str, text: str) -> str:
    """Describe an answer using the prior prompt without changing its wording."""
    quoted = f'"{text}"'
    if any(word in question for word in ("begin", "start", "onset", "কবে শুরু")):
        return f"When asked about timing, {author.lower()} said {quoted}."
    if any(word in question for word in ("medicines", "medications", "ওষুধ")):
        return f"When asked about current medicines, {author.lower()} replied {quoted}."
    if any(word in question for word in ("allerg", "অ্যালার্জি")):
        return f"When asked about allergies, {author.lower()} replied {quoted}."
    if any(word in question for word in ("improved", "worsened", "same", "over time", "কমেছে", "বেড়েছে")):
        return f"When asked how it changed over time, {author.lower()} reported {quoted}."
    if any(word in question for word in ("worse", "often", "pattern", "ঘন ঘন")):
        return f"They described the pattern as {quoted}."
    if any(word in question for word in ("daily activities", "sleep", "eating", "দৈনন্দিন")):
        return f"They mentioned {quoted} when asked about daily impact."
    if any(word in question for word in ("other symptoms", "other details", "আর কোনো লক্ষণ")):
        return f"They also reported {quoted}."
    if any(word in question for word in ("severe", "severity", "তীব্র")):
        return f"They described the severity as {quoted}."
    return f"Additional reported detail: {quoted}."


def deterministic_conversation_summary(
    messages: list[dict[str, Any]],
    main_concern: str,
) -> str:
    """Summarize source statements cautiously, retaining patient wording in quotes."""
    patient_messages = [
        message for message in messages
        if message.get("author") in {"Patient", "Caregiver"}
        and isinstance(message.get("text"), str)
    ]
    reporter = patient_messages[0]["author"].lower() if patient_messages else "patient/caregiver"
    if has_substantive_concern(main_concern):
        clauses = [f'{reporter.capitalize()} reported a main concern of "{main_concern}".']
    else:
        clauses = [f"{reporter.capitalize()} has not yet reported a specific concern."]

    pending_question = ""
    seen: set[str] = {main_concern.casefold()} if has_substantive_concern(main_concern) else set()
    for message in messages:
        author = message.get("author")
        text = message.get("text")
        if not isinstance(text, str):
            continue
        if author == "CARETAI":
            pending_question = text.casefold()
            continue
        if author not in {"Patient", "Caregiver"} or is_nonclinical_greeting(text):
            continue
        normalized = text.casefold().strip()
        if normalized in seen:
            continue
        seen.add(normalized)
        clauses.append(_context_clause(pending_question, author, text))

    return " ".join(clauses)

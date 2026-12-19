"""Conservative, evidence-linked clinical fact extraction and concise summaries."""

from __future__ import annotations

import re
from typing import Any

from app.pipeline.conversation_summary import NOT_REPORTED, extract_main_concern, has_substantive_concern
from app.pipeline.fact_extraction import (
    CORRECTION_CUE,
    DECLINED_ANSWER,
    EXPLICIT_DENIAL,
    UNCERTAIN_CONTEXT,
    extract_fact,
    is_uncertain_answer,
    is_unknown_answer,
)
from app.pipeline.safety_checks import assess_safety


SYMPTOMS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Eye pain", re.compile(r"\b(?:eye pain|pain in (?:my |the )?(?:(?:left|right|both) )?eye|(?:my |the )?eye (?:hurts?|is aching)|ocular pain|eyeache)\b", re.I)),
    ("Fever", re.compile(r"\b(?:fever|feverish|high temperature)\b|জ্বর", re.I)),
    ("Headache", re.compile(r"\b(?:headaches?|head\s+aches?|migraine|head pain|(?:my\s+)?head (?:hurts?|is aching|has been aching))\b|মাথাব্যথা|মাথা ব্যথা", re.I)),
    ("Abdominal pain", re.compile(r"\b(?:abdominal pain|abdominal discomfort|stomachache|stomach ache|stomach pain|belly pain|(?:my|the) stomach (?:hurts?|has been hurting)|(?:my|the) belly (?:hurts?|has been hurting))\b|পেটে ব্যথা|পেট ব্যথা", re.I)),
    ("Cough", re.compile(r"\bcough(?:ing)?\b|কাশি", re.I)),
    ("Chest discomfort", re.compile(r"\b(?:chest pain|chest pressure|chest discomfort|chest tightness|(?:my|the) chest hurts?|pain in (?:my|the) chest)\b|বুকে ব্যথা|বুকে অস্বস্তি", re.I)),
    ("Breathing difficulty", re.compile(r"\b(?:shortness of breath|difficulty breathing|trouble breathing|breathing difficulty|breathing problem|can't breathe|cannot breathe)\b|শ্বাসকষ্ট|শ্বাস নিতে কষ্ট", re.I)),
    ("Nausea", re.compile(r"\b(?:nausea|nauseated|nauseous|feel(?:ing)? sick|feel(?:ing)? like (?:throwing up|vomiting)|urge to vomit|about to vomit)\b|বমি বমি ভাব", re.I)),
    ("Vomiting", re.compile(r"\b(?:vomit(?:ed|ing)?|threw up|throw(?:ing)? up)\b|বমি", re.I)),
    ("Diarrhea", re.compile(r"\bdiarrh(?:ea|oea)\b|\bloose stools?\b|ডায়রিয়া|ডায়রিয়া", re.I)),
    ("Chills", re.compile(r"\bchills?\b|কাঁপুনি", re.I)),
    ("Neck stiffness", re.compile(r"\b(?:neck stiffness|stiff neck)\b|ঘাড় শক্ত", re.I)),
    ("Light sensitivity", re.compile(r"\b(?:sensitivity to light|light sensitivity|photophobia)\b|আলোতে অস্বস্তি", re.I)),
    ("Confusion", re.compile(r"\bconfusion\b|বিভ্রান্তি", re.I)),
    ("Unusual drowsiness", re.compile(r"\b(?:unusual drowsiness|very drowsy|hard to stay awake|difficulty staying awake)\b|অস্বাভাবিক ঘুমঘুম", re.I)),
    ("Dizziness", re.compile(r"\b(?:dizz(?:y|iness)|lightheaded)\b|মাথা ঘোরা", re.I)),
    ("Rash", re.compile(r"\brash\b|র‍্যাশ|ফুসকুড়ি|ফুসকুড়ি", re.I)),
    ("Sore throat", re.compile(r"\bsore throat\b|গলা ব্যথা", re.I)),
    ("Body aches", re.compile(r"\b(?:body aches?|muscle aches?|myalgia)\b", re.I)),
    ("Sweating", re.compile(r"\b(?:sweating|night sweats?)\b", re.I)),
    ("Wheezing", re.compile(r"\bwheez(?:e|ing)\b", re.I)),
    ("Visual changes", re.compile(r"\b(?:blurred vision|blurry vision|double vision|reduced vision|vision loss|vision changes?)\b", re.I)),
    ("Eye redness", re.compile(r"\b(?:redness|red eye|red eyes)\b", re.I)),
    ("Eye swelling", re.compile(r"\b(?:swelling|swollen) (?:in |around )?(?:my )?eye\b|\beye swelling\b", re.I)),
    ("Eye discharge", re.compile(r"\beye discharge\b|\bdischarge from (?:my )?eye\b", re.I)),
    ("Eye itching", re.compile(r"\b(?:itchy eyes?|itching eyes?)\b", re.I)),
    ("Watering eyes", re.compile(r"\b(?:watery eyes?|eyes? (?:(?:are|is) )?watering|tearing eyes?)\b", re.I)),
    ("Weakness", re.compile(r"\b(?:weakness|weak|one-sided weakness)\b", re.I)),
    ("Fatigue", re.compile(r"\b(?:fatigue|tiredness|tired|exhaustion|exhausted)\b", re.I)),
    ("Fainting", re.compile(r"\b(?:faint(?:ed|ing)?|passed out|loss of consciousness)\b", re.I)),
    ("Constipation", re.compile(r"\bconstipat(?:ed|ion)\b", re.I)),
    ("Urinary symptoms", re.compile(r"\b(?:painful urination|pain when urinating|burning when urinating|urinary symptoms?)\b", re.I)),
    ("Blood in stool", re.compile(r"\b(?:blood in (?:the )?stool|bloody stool|bloody bowel movement)\b", re.I)),
    ("Blood in vomit", re.compile(r"\b(?:blood in (?:the )?vomit|vomiting blood)\b", re.I)),
    ("Anxiety", re.compile(r"\b(?:anxiety|anxious|panic attack)\b", re.I)),
    ("Depressed mood", re.compile(r"\b(?:depressed|depression|low mood)\b", re.I)),
)

_NEGATION = re.compile(
    r"\b(?:no|not|never|without|den(?:y|ies|ied)|don't|do not|doesn't|does not|hasn't|has not|isn't|is not)"
    r"(?:\s+(?:any|a|an|the|have|having|had|feel|feeling|experience|experiencing|currently|being|of|with|my|his|her|their)){0,5}\s*$",
    re.I,
)
_UNCERTAIN = UNCERTAIN_CONTEXT
_ONSET = re.compile(
    r"\b(?:since\s+)?(yesterday|today|last\s+night|this\s+morning|(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:hours?|days?|weeks?)\s+ago)\b|"
    r"\bfor\s+(?:about\s+)?((?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|a\s+few|several)\s+(?:hours?|days?|weeks?))\b|"
    r"\b(?:started|began|beginning)\s+(?:about\s+)?(yesterday|today|last\s+night|this\s+morning|(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:hours?|days?|weeks?)\s+ago)\b|"
    r"\b(?:sudden(?:ly)?|gradual(?:ly)?)\s+(?:onset|start)?\b",
    re.I,
)
_TEMPORAL_ONSET = re.compile(
    r"\b(?:(?:since\s+)?(?:yesterday|today|last\s+night|this\s+morning|(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:hours?|days?|weeks?)\s+ago)|"
    r"for\s+(?:about\s+)?(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|a\s+few|several)\s+(?:hours?|days?|weeks?))\b",
    re.I,
)
_TEMPERATURE = re.compile(
    r"\b(?:temperature|temp)(?:\s+(?:was|is|of|reached|measured))?\s*(?:at\s*)?(\d{2,3}(?:\.\d+)?)\s*°?\s*(c|celsius|f|fahrenheit|degrees?)?\b|"
    r"\b(\d{2,3}(?:\.\d+)?)\s*°?\s*(c|f)\b",
    re.I,
)
_NOT_ASKED_DETAIL = {"not yet asked", "not yet assessed"}
_UNKNOWN_DETAIL = {
    "not provided yet", "not provided", "not reported", "not mentioned",
    "unknown", "patient/caregiver said they do not know",
}


def _status(text: str, match: re.Match[str]) -> str:
    clause_start = max((text.rfind(mark, 0, match.start()) for mark in ".!?;"), default=-1) + 1
    prefix = text[max(clause_start, match.start() - 90):match.start()]
    positive_pivot = re.search(r"\b(?:but|however|although|and\s+(?:i\s+)?(?:have|do|am)|also\s+(?:i\s+)?(?:have|do|am))\b", prefix, re.I)
    if positive_pivot:
        prefix = prefix[positive_pivot.end():]
    compound_denial = re.search(
        r"\b(?:no|not|never|without|den(?:y|ies|ied)|don't|do not|doesn't|does not|hasn't|has not|isn't|is not)\b"
        r"[^.!?;]{0,80}(?:\b(?:and|or|nor)\b|,)\s*$",
        prefix,
        re.I,
    )
    if _NEGATION.search(prefix) or compound_denial:
        return "denied"
    if _UNCERTAIN.search(prefix):
        return "uncertain"
    return "reported"


def _onset_value(text: str) -> str | None:
    temporal = _TEMPORAL_ONSET.search(text)
    if temporal:
        value = temporal.group(0)
    else:
        match = _ONSET.search(text)
        value = next((group for group in match.groups() if group), "") if match else ""
        if not value and match:
            value = match.group(0)
    return value[:1].upper() + value[1:] if value else None


def _category_for_label(label: str) -> str:
    value = label.casefold()
    if any(term in value for term in ("onset", "duration", "timeline", "course", "location", "character", "severity", "frequency", "pattern", "progression", "aggravat", "reliev", "impact", "function", "temperature")):
        return "history_of_present_illness"
    if any(term in value for term in ("medical history", "health history", "medication", "medicine", "allerg")):
        return "medical_background"
    if any(term in value for term in ("previous episode", "similar episode", "prior episode")):
        return "history_of_present_illness"
    if any(term in value for term in ("symptom", "finding", "warning sign")):
        return "clinical_findings"
    return "additional_information"


def _fact_domain(label: str, question_id: str | None = None) -> str:
    key = f"{question_id or ''} {label}".casefold().replace("-", "_")
    if question_id == "fever_neurologic_clarification":
        return "fever_neurologic_warning"
    if any(term in key for term in ("previous", "prior_episode", "similar_episode")):
        return "previous_episodes"
    if question_id in {"common_allergies", "allergies"} or "allerg" in key:
        return "known_allergies"
    if question_id == "common_medical_history" or "medical_history" in key or "health_history" in key:
        return "medical_history"
    if question_id == "common_medications" or any(term in key for term in ("medication", "medicine", "drug")):
        return "medication_use"
    if "temperature unit" in key or "unit" in key and "temperature" in key:
        return "temperature_unit"
    if "temperature" in key or "fever_temperature" in key:
        return "measured_temperature"
    if question_id and re.match(r"^(?:abdominal|headache|fever|eye|cough|chest|mental)_", question_id):
        return question_id
    if "_treatment" in key:
        return "medication_use"
    if "allerg" in key:
        return "known_allergies"
    if "medical_history" in key or "health_history" in key or "medical history" in key or "health history" in key:
        return "medical_history"
    if "regular current medication" in key:
        return "regular_current_medications"
    if any(term in key for term in ("medication", "medicine", "drug")):
        return "medication_use"
    if any(term in key for term in ("associated symptom", "other symptom")):
        return "associated_symptoms"
    return re.sub(r"[^a-z0-9]+", "_", label.casefold()).strip("_") or "additional_information"


def _clinical_fact(
    label: str,
    value: str,
    status: str,
    source_ids: list[str] | None = None,
    *,
    category: str | None = None,
    corrected: bool = False,
    domain: str | None = None,
    question_id: str | None = None,
) -> dict[str, Any]:
    if corrected and status in {"reported", "corrected"}:
        status = "corrected"
    return {
        "label": label,
        "value": value,
        "normalized_value": value,
        "status": status,
        "category": category or _category_for_label(label),
        "domain": domain or _fact_domain(label, question_id),
        "question_id": question_id,
        "source_message_ids": list(source_ids or []),
        "clarification_required": status in {"uncertain", "unknown", "declined", "unanswered", "not_asked"},
        **({"corrected": True} if corrected else {}),
    }


def _hpi_facts(
    patient_messages: list[dict[str, Any]],
    answer_contexts: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    patterns: tuple[tuple[str, re.Pattern[str]], ...] = (
        ("Pattern", re.compile(r"\b(?:sudden(?:ly)?|gradual(?:ly)?|came on suddenly)\b", re.I)),
        ("Location", re.compile(r"\b(?:(?:left|right)\s+(?:upper|lower)\s+(?:quadrant|side|abdomen|stomach)|(?:left|right|upper|lower|middle|central|both|one)\s+(?:side(?: of (?:my )?(?:head|stomach|abdomen|chest))?|quadrant|temple|temples|forehead|back of (?:the )?head|abdomen|stomach|belly)|(?:my )?temples|behind (?:my )?eyes|across (?:my )?forehead|top of (?:my )?head|back of (?:my )?head|(?:right|left) side|around (?:my )?(?:belly button|navel)|near (?:my )?(?:navel|belly button))\b", re.I)),
        ("Eye laterality", re.compile(r"\b(?:left|right|both)\s+eyes?\b|\b(?:left|right)\s+eye\b", re.I)),
        ("Character", re.compile(r"\b(?:throbbing|pulsing|sharp|dull|aching|pressure-like|pressure|burning|cramping|twisting|turning|stabbing|gripping|squeezing|gnawing|knot[- ]like|gritty|scratchy)\b", re.I)),
        ("Severity", re.compile(r"\b(?:mild(?:ly)?|moderate(?:ly)?|severe(?:ly)?|(?:\d{1,2})\s*(?:/|out of)\s*10|(?:one|two|three|four|five|six|seven|eight|nine|ten)\s+out of ten|hurts? a lot|quite painful|not too bad)\b", re.I)),
        ("Frequency", re.compile(r"\b(?:constant(?:ly)?|intermittent(?:ly)?|comes and goes|at night|in the morning|every\s+(?:\d+|one|two|few)\s+(?:hours?|days?)|(?:one|two|three|four|five|several)\s+times|once|twice|several times)\b", re.I)),
        ("Progression", re.compile(r"\b(?:getting worse|worsening|worsened|getting better|improving|improved|stayed the same|unchanged)\b", re.I)),
        ("Aggravating factors", re.compile(r"\b(?:worse|worsens|worsened)\s+(?:with|when|after|by)\s+[^.!?;,]{1,70}", re.I)),
        ("Relieving factors", re.compile(r"\b(?:better|improves|improved|relieved)\s+(?:with|when|after|by)\s+[^.!?;,]{1,70}", re.I)),
    )
    results: dict[str, dict[str, Any]] = {}
    for message in patient_messages:
        text = message["text"]
        message_id = message.get("id")
        source_ids = [message_id] if isinstance(message_id, str) else []
        onset = _onset_value(text)
        if onset:
            results["Onset"] = _clinical_fact("Onset", onset, "reported", source_ids, category="history_of_present_illness", corrected=bool(CORRECTION_CUE.search(text)))
        context = (answer_contexts or {}).get(str(message_id or ""), {})
        question_id = str(context.get("question_id") or "")
        for label, pattern in patterns:
            if label == "Frequency" and (question_id == "prior_episode" or question_id.endswith("_previous")):
                continue
            match = pattern.search(text)
            if not match:
                continue
            if label == "Character":
                matched_character = " ".join(match.group(0).split()).strip(" .,!?:;")
                legacy_character = re.fullmatch(
                    r"(?:throbbing|pulsing|sharp|dull|aching|pressure-like|pressure|burning|cramping|gritty|scratchy)",
                    matched_character,
                    re.I,
                )
                value = matched_character if legacy_character else (_character_value(text) or matched_character)
            elif label == "Severity":
                matched_severity = " ".join(match.group(0).split()).strip(" .,!?:;")
                legacy_severity = re.fullmatch(r"(?:mild(?:ly)?|moderate(?:ly)?|severe(?:ly)?)", matched_severity, re.I)
                value = matched_severity if legacy_severity else (_severity_value(text) or matched_severity)
            else:
                value = " ".join(match.group(0).split()).strip(" .,!?:;")
            status = "uncertain" if _UNCERTAIN.search(text[:match.start()]) else "reported"
            candidate = _clinical_fact(label, value[:90], status, source_ids, category="history_of_present_illness", corrected=bool(CORRECTION_CUE.search(text)))
            if label not in results or candidate.get("corrected"):
                results[label] = candidate
    return list(results.values())


def _temperature_value(text: str, *, temperature_context: bool = False) -> str | None:
    match = _TEMPERATURE.search(text)
    if match:
        number = match.group(1) or match.group(3)
        unit = (match.group(2) or match.group(4) or "").casefold()
        if unit in {"c", "celsius"}:
            return f"{number} °C"
        if unit in {"f", "fahrenheit"}:
            return f"{number} °F"
        if unit in {"degree", "degrees"}:
            return f"{number} degrees"
        return f"{number} (unit not specified)" if temperature_context else number

    degree_word = re.search(r"\b(\d{2,3}(?:\.\d+)?)\s*(?:°\s*)?(degrees?)\b", text, re.I)
    if degree_word:
        return f"{degree_word.group(1)} degrees"
    if temperature_context:
        number = re.search(r"\b(\d{2,3}(?:\.\d+)?)\b", text)
        if number:
            return f"{number.group(1)} (unit not specified)"
    return None


def _temperature_unit_is_explicit(text: str) -> bool:
    return bool(re.search(r"(?:°\s*[CF]\b|\b(?:celsius|fahrenheit)\b|\bdegrees?\s*(?:C|F)\b)", text, re.I))


_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


def _severity_value(raw: str) -> str | None:
    explicit = re.search(
        r"\b(?P<score>10|\d{1,2}|zero|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:/|out of)\s*(?:10|ten)\b",
        raw,
        re.I,
    )
    score = explicit.group("score") if explicit else None
    if score is None:
        tokens = re.findall(r"\b(10|\d{1,2}|zero|one|two|three|four|five|six|seven|eight|nine|ten)\b", raw, re.I)
        unrelated_unit = re.search(r"\b(?:mg|ml|mcg|micrograms?|tablets?|pills?|capsules?|years? old)\b", raw, re.I)
        if len(tokens) == 1 and not unrelated_unit:
            score = tokens[0]
    if score is not None:
        numeric = _NUMBER_WORDS.get(score.casefold())
        if numeric is None:
            try:
                numeric = int(score)
            except ValueError:
                numeric = -1
        if 0 <= numeric <= 10:
            return f"{numeric}/10"
    qualitative = re.search(r"\b(?:mild|moderate|severe|intense|slight|a lot|quite painful|not too bad)\b", raw, re.I)
    if qualitative:
        return " ".join(qualitative.group(0).split()).title()
    return None


def _character_value(raw: str) -> str | None:
    choices = (
        (r"\b(?:twist(?:ing)?|turning)\b", "Twisting/cramping sensation"),
        (r"\bcramp(?:ing)?\b", "Cramping"),
        (r"\b(?:sharp|stabbing)\b", "Sharp/stabbing"),
        (r"\b(?:dull|aching|ache)\b", "Dull/aching"),
        (r"\b(?:burning|burns?)\b", "Burning"),
        (r"\b(?:pressure|squeezing|tight)\b", "Pressure/squeezing"),
        (r"\b(?:throbbing|pulsing|pounding)\b", "Throbbing/pulsing"),
        (r"\b(?:gnawing|gripping)\b", "Gnawing/gripping"),
        (r"\bknot[- ]like\b", "Knot-like sensation"),
        (r"\b(?:gritty|scratchy)\b", "Gritty/scratchy"),
    )
    for pattern, value in choices:
        if re.search(pattern, raw, re.I):
            return value
    return None


def _compact_value(label: str, raw: str) -> str:
    normalized = " ".join(raw.casefold().split()).strip(" .,!?:;؟")
    if normalized in _NOT_ASKED_DETAIL:
        return "Not yet assessed"
    if normalized in _UNKNOWN_DETAIL or is_unknown_answer(raw):
        return "Unknown"
    if normalized == "reported in opening statement":
        return "Reported in opening statement"
    label_key = label.casefold()
    if "onset" in label_key or "timeline" in label_key or "duration" in label_key:
        return _onset_value(raw) or _normalize_answer(raw)
    if "temperature" in label_key:
        return _temperature_value(raw) or _normalize_answer(raw)
    if "severity" in label_key:
        return _severity_value(raw) or _normalize_answer(raw)
    if "character" in label_key or "quality" in label_key:
        return _character_value(raw) or _normalize_answer(raw)
    if "medication" in label_key or "medicine" in label_key:
        if re.search(r"\b(?:no|none|not taking)\s+(?:current\s+)?(?:medications?|medicines?)\b", raw, re.I):
            return "None reported"
        value = re.sub(r"^(?:i am|i'm|we are|the patient is)?\s*(?:currently\s+)?(?:taking|takes|use|using)\s+", "", raw.strip(), flags=re.I)
        return _normalize_answer(value)
    if "allerg" in label_key:
        if re.search(r"\bno\s+(?:known\s+)?allerg(?:y|ies)\b", raw, re.I):
            return "None reported"
        allergy = re.search(r"\b(?:allergic to|allergy to|allergic with)\s+([^.!?;]+)", raw, re.I)
        if allergy:
            return _normalize_answer(allergy.group(1))
    if "location" in label_key:
        words = re.findall(r"\b(?:upper|lower|left|right|middle)\b", raw, re.I)
        if words:
            direction = " ".join(dict.fromkeys(words)).casefold()
            if re.search(r"\bside\b", raw, re.I):
                return f"{direction} side"
            return direction.title()
    if re.search(r"\bno\s+(?:other|additional)\s+symptoms\b", raw, re.I):
        return "None reported"
    return _normalize_answer(raw)


def _normalize_answer(raw: str) -> str:
    value = " ".join(raw.split()).strip(" .,!?:;")
    value = re.sub(r"^(?:i am|i'm|i have|i've got|i take|i'm taking|we are|the patient is|the patient has)\s+", "", value, flags=re.I)
    value = re.sub(r"^(?:currently\s+)?(?:taking|takes|use|using)\s+", "", value, flags=re.I)
    return value if len(value) <= 120 else value[:117].rstrip() + "…"


def _infer_question_id(question: str, concern: str = "") -> str | None:
    """Infer a domain for legacy or provider-authored prompts when no stored ID exists."""
    if not question:
        return None
    from app.pipeline.clinical_question_bank import matching_complaints

    text = question.casefold()
    if re.search(r"anything else about your condition|anything else.*symptoms", text):
        return "final_open_question"
    concern_matches = matching_complaints(concern)
    question_matches = matching_complaints(question)
    complaint = (concern_matches or question_matches or [None])[0]
    complaint_prefix = {
        "eye_pain": "eye",
        "sore_throat": "throat",
        "abdominal_pain": "abdominal",
        "chest_discomfort": "chest",
        "mental_health": "mental",
    }.get(complaint, complaint)
    if re.search(r"allerg|sensitivity", text):
        return "common_allergies"
    if re.search(r"medicines?|medications?|drugs?|supplements?|dose|taking anything", text):
        if complaint == "fever" and re.search(r"for (?:the )?fever", text):
            return "fever_treatment"
        return "common_medications"
    if re.search(r"health condition|medical history|health history|hospital stay|operation", text):
        return "common_medical_history"
    if re.search(r"similar .*before|episode.*before|experienced .*before|first time|previous episode", text):
        if complaint_prefix == "mental":
            return "mental_previous_care"
        return f"{complaint_prefix}_previous" if complaint_prefix else "prior_episode"

    if complaint == "eye_pain":
        if re.search(r"which eye|affected eye|কোন চোখ", text):
            return "eye_laterality"
        if re.search(r"blurred|double|reduced vision|vision changes", text):
            return "eye_vision"
        if re.search(r"injury|chemical|contact lens", text):
            return "eye_injury"
        if re.search(r"redness|swelling|discharge|watering|itching|sensitivity to light", text):
            return "eye_appearance"
    if complaint == "sore_throat" and re.search(r"swallow|saliva|গিলতে|লালা", text):
        return "throat_swallowing"
    if complaint == "fever" and re.search(r"temperature|thermometer|reading|unit", text):
        return "fever_temperature"

    if complaint == "abdominal_pain" and re.search(r"urinary|urination|urinating|pee", text):
        return "abdominal_urinary"
    if complaint == "abdominal_pain" and re.search(r"meal|eating|food|after you eat", text):
        return "abdominal_eating"
    if complaint == "abdominal_pain" and re.search(r"spread|radiat|move to another|travel to another", text):
        return "abdominal_radiation"
    if complaint == "abdominal_pain" and re.search(r"digestive|bowel|constipat|diarrh|vomit|nausea", text):
        return "abdominal_associated"
    if re.search(r"stiff neck|confusion|stay(?:ing)? awake|warning sign|breathing problem|blood in", text):
        if complaint_prefix:
            return f"{complaint_prefix}_neurologic_warning" if complaint_prefix == "fever" else f"{complaint_prefix}_warning_signs"
    if re.search(r"other symptoms|associated symptoms|symptoms.*along with", text):
        return f"{complaint_prefix}_associated" if complaint_prefix else None
    if re.search(r"how severe|severity|intensity|how bad|0\s*(?:-|to)\s*10|1\s*(?:-|to)\s*10", text):
        if complaint_prefix in {"eye", "headache", "abdominal", "chest", "throat"}:
            return f"{complaint_prefix}_severity"
        return "severity"
    if re.search(r"describe|description|character|quality|what does .* feel like|how does .* feel", text):
        if complaint_prefix in {"eye", "headache", "abdominal", "chest", "cough"}:
            return f"{complaint_prefix}_character"
    if re.search(r"where|location|which part|which area|whereabouts", text):
        if complaint_prefix == "eye":
            return "eye_laterality"
        if complaint_prefix in {"headache", "abdominal"}:
            return f"{complaint_prefix}_location"
    if re.search(r"constant|come and go|frequenc(?:y|ies)|frequently|how often|pattern", text):
        if complaint_prefix:
            return f"{complaint_prefix}_pattern"
    if re.search(r"how long does each|duration of each|each episode", text):
        return f"{complaint_prefix}_duration" if complaint_prefix == "abdominal" else f"{complaint_prefix}_onset" if complaint_prefix else None
    if re.search(r"daily activities|affect(?:ing)? your day|impact", text):
        return f"{complaint_prefix}_impact" if complaint_prefix else None
    if re.search(r"when did|when .*begin|when .*start|onset", text):
        return f"{complaint_prefix}_onset" if complaint_prefix else None
    return None


def _canonical_legacy_question_id(question_id: str | None, label: str, concern: str) -> str | None:
    """Upgrade generic legacy rows only when the complaint gives one safe domain."""
    if question_id not in {"pattern", "frequency_and_pattern", "prior_episode", "daily_impact"}:
        return question_id
    from app.pipeline.clinical_question_bank import matching_complaints

    complaints = matching_complaints(concern)
    if len(complaints) != 1:
        return question_id
    complaint = complaints[0]
    aliases = {
        "pattern": {
            "fever": "fever_pattern", "headache": "headache_pattern",
            "abdominal_pain": "abdominal_pattern", "cough": "cough_character",
        },
        "frequency_and_pattern": {
            "fever": "fever_pattern", "headache": "headache_pattern",
            "abdominal_pain": "abdominal_pattern", "cough": "cough_character",
        },
        "prior_episode": {
            "eye_pain": "eye_previous", "fever": "fever_previous",
            "headache": "headache_previous", "abdominal_pain": "abdominal_previous",
            "cough": "cough_previous", "chest_discomfort": "chest_previous",
            "mental_health": "mental_previous_care",
        },
        "daily_impact": {
            "fever": "fever_impact", "headache": "headache_impact",
            "cough": "cough_impact", "mental_health": "mental_function",
        },
    }
    return aliases[question_id].get(complaint, question_id)


def _answer_contexts(messages: list[dict[str, Any]], visit: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Pair each unchanged patient answer with the immediately preceding assistant question."""
    details_by_message: dict[str, dict[str, Any]] = {}
    for item in visit.get("notMentioned") or []:
        if isinstance(item, dict) and isinstance(item.get("source_message_id"), str):
            details_by_message[item["source_message_id"]] = item

    contexts: dict[str, dict[str, Any]] = {}
    question_text = ""
    question_message_id: str | None = None
    concern = str(visit.get("mainConcern") or "")
    for message in messages:
        author = message.get("author")
        text = message.get("text")
        if not isinstance(text, str):
            continue
        if author == "CARETAI":
            question_text = text
            question_message_id = message.get("id") if isinstance(message.get("id"), str) else None
            continue
        if author not in {"Patient", "Caregiver"}:
            continue
        message_id = message.get("id") if isinstance(message.get("id"), str) else None
        stored = details_by_message.get(message_id or "", {})
        question_id = stored.get("question_id") or _infer_question_id(question_text, concern)
        if isinstance(question_id, str):
            question_id = _canonical_legacy_question_id(question_id, str(stored.get("label") or ""), concern)
        contexts[message_id or f"answer-{len(contexts)}"] = {
            "patient_message_id": message_id,
            "assistant_message_id": question_message_id,
            "question_id": question_id if isinstance(question_id, str) else None,
            "source_question": question_text or None,
            "original_wording": text,
        }
    return contexts


def _paired_answer_status(question: dict[str, str], answer: str) -> str:
    status = extract_fact(question, answer).response_status
    if status == "not_relevant":
        status = "unanswered"
    safety_domains = {
        "fever_neurologic_warning", "fever_neurologic_clarification",
        "headache_warning_signs", "abdominal_warning_signs", "cough_warning_signs",
        "chest_warning_signs", "mental_safety", "throat_swallowing",
    }
    if status == "unanswered" and question.get("id") not in safety_domains and not re.match(
        r"^(?:what do you mean|what does that mean|i don't understand|i do not understand|"
        r"could you repeat|can you repeat|please repeat|say that again|pardon|huh)(?:[.!?]\s*)?$",
        answer.strip(),
        re.I,
    ):
        # The answer is linked to this exact adaptive prompt; preserve substantive free text
        # even when a narrow legacy domain matcher does not recognize its wording.
        status = "reported"
    return status


def _is_none_of_options(text: str) -> bool:
    return bool(re.search(
        r"\b(?:not any of (?:them|those|these|the above)|none of (?:them|those|these|the above)|"
        r"not any of them|none of them)\b",
        text,
        re.I,
    ))


def _is_global_symptom_denial(text: str) -> bool:
    return _is_none_of_options(text) or bool(re.fullmatch(
        r"\s*(?:no|nope|none|neither|not at all|no symptoms|none reported)[.!?\s]*",
        text,
        re.I,
    ))


def _question_options(question: str) -> list[str]:
    labels = [label for label, pattern in SYMPTOMS if pattern.search(question)]
    if re.search(r"difficulty staying awake|hard to stay awake", question, re.I):
        labels.append("Unusual drowsiness")
    if re.search(r"breathing problem", question, re.I):
        labels.append("Breathing difficulty")
    return list(dict.fromkeys(labels))


def _parse_reported_medications(text: str) -> list[tuple[str | None, str | None, bool]]:
    """Parse explicitly named medicines separately; never infer missing attributes."""
    action = re.search(
        r"\b(?:took|have taken|has taken|used|have used|am taking|are taking|take|taking)\s+(?:(?:a|an|some|the)\s+)?",
        text,
        re.I,
    )
    if not action or re.search(
        r"\b(?:not taking anything|not taking any (?:medications?|medicines?|drugs?)|"
        r"taking nothing|took nothing|take nothing|used nothing|have taken nothing)\b",
        text,
        re.I,
    ):
        return []

    tail = re.split(r"\b(?:at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?|today|yesterday|this morning|tonight|for the current complaint|for this complaint|for this problem|because)\b", text[action.end():], maxsplit=1, flags=re.I)[0]
    explicit_time = bool(re.search(r"\b(?:at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?|today|yesterday|this morning|tonight)\b", text, re.I))
    segments = re.split(r"\s*(?:[,;]|\band\b|\bor\b)\s*", tail, flags=re.I)
    results: list[tuple[str | None, str | None, bool]] = []
    generic_names = {
        "medicine", "medicines", "medication", "medications", "drug", "drugs",
        "supplement", "supplements", "pain medicine", "pain medication",
        "painkiller", "painkillers", "pain reliever", "pain relievers",
        "nothing", "none", "no medication", "no medicine", "no drug",
    }
    for segment in segments:
        segment = re.sub(r"^(?:a|an|some|the)\s+", "", segment.strip(), flags=re.I)
        amount_match = re.search(
            r"\b(\d+(?:\.\d+)?)\s*(ml|milliliters?|millilitres?|mg|g|mcg|micrograms?|tablets?|pills?|capsules?)\b",
            segment,
            re.I,
        )
        amount = None
        if amount_match:
            unit = amount_match.group(2).casefold()
            unit = {"milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml"}.get(unit, unit)
            amount = f"{amount_match.group(1)} {unit}"
            segment = segment[:amount_match.start()] + " " + segment[amount_match.end():]
        segment = re.sub(r"\b(?:for|because|on)\s+.*$", "", segment, flags=re.I).strip(" .,!?:;")
        name_match = re.match(r"([A-Za-z][\w'’/-]*(?:\s+[A-Za-z][\w'’/-]*){0,3})", segment, re.I)
        name = " ".join(name_match.group(1).split()).title() if name_match else None
        if name and name.casefold() in generic_names:
            name = None
        if name or amount or segment.strip():
            results.append((name, amount, explicit_time))
    return results


def _parse_reported_medication(text: str) -> tuple[str | None, str | None, bool] | None:
    """Backward-compatible first-medication view used by legacy fact fields."""
    parsed = _parse_reported_medications(text)
    return parsed[0] if parsed else None


def _parse_allergen(text: str) -> str | None:
    match = re.search(r"\ballergic\s+(?:to|with)\s+([^,.;!?]+)", text, re.I)
    if not match:
        match = re.search(r"\b(?:have|has|got)\s+(?:a|an)?\s*([^,.;!?]+?)\s+allerg(?:y|ies)\b", text, re.I)
    if not match:
        match = re.search(r"\b((?:[A-Za-z][\w'/-]*\s+){0,2}[A-Za-z][\w'/-]*)\s+allerg(?:y|ies)\b", text, re.I)
        if match and re.search(r"\b(?:provide|information|details|history|prefer|rather|answer|share|report|my|your|our|his|her|their)\b", match.group(1), re.I):
            match = None
    if not match:
        return None
    value = re.sub(r"^(?:well\s*,?\s*)?(?:i|we|they|patient)\s+(?:just\s+)?(?:have|has|got|am|are)\s+(?:a|an)?\s*", "", match.group(1), flags=re.I)
    value = re.sub(r"^(?:a|an|the)\s+", "", value.strip(), flags=re.I)
    return value[:1].upper() + value[1:] if value else None


def _parse_allergy_reaction(text: str) -> str | None:
    """Return explicit reaction details without treating a bare allergy as a reaction."""
    patterns = (
        (re.compile(r"\b(?:(?P<skin>skin\s+))?rash(?:es)?\b", re.I), "Rash"),
        (re.compile(r"\bswelling\b", re.I), "Swelling"),
        (re.compile(r"\bhives?\b", re.I), "Hives"),
        (re.compile(r"\bsneezing\b", re.I), "Sneezing"),
        (re.compile(r"\banaphylaxis\b", re.I), "Anaphylaxis"),
        (re.compile(r"\bitch(?:ing)?\b", re.I), "Itching"),
    )
    reactions: list[str] = []
    for pattern, label in patterns:
        for match in pattern.finditer(text):
            preceding_text = text[max(0, match.start() - 48):match.start()]
            preceding_clause = re.split(r"\b(?:but|however|although)\b|[,.;!?]", preceding_text, flags=re.I)[-1]
            if re.search(
                r"\b(?:no|not|never|without|den(?:y|ies|ied)|don't|do not|doesn't|does not)\b",
                preceding_clause,
                re.I,
            ):
                continue
            reaction = "Skin rash" if match.groupdict().get("skin") else label
            if reaction not in reactions:
                reactions.append(reaction)
    return "; ".join(reactions) or None


def _paired_question_answer_history(
    messages: list[dict[str, Any]],
    contexts: dict[str, dict[str, Any]],
    facts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_source: dict[str, list[dict[str, Any]]] = {}
    for fact in facts:
        for source_id in fact.get("source_message_ids", []):
            by_source.setdefault(source_id, []).append({
                "label": fact.get("label"),
                "value": fact.get("value"),
                "status": fact.get("status"),
                "domain": fact.get("domain"),
            })
    rows = []
    for message in messages:
        if message.get("author") not in {"Patient", "Caregiver"} or not isinstance(message.get("text"), str):
            continue
        message_id = message.get("id") if isinstance(message.get("id"), str) else None
        context = contexts.get(message_id or "", {})
        question_id = context.get("question_id")
        rows.append({
            "question_id": question_id,
            "source_question": context.get("source_question"),
            "patient_answer": message["text"],
            "clinical_domain": _fact_domain(str(question_id or "conversation_detail"), question_id),
            "extracted_facts": by_source.get(message_id or "", []),
            "evidence_reference": {
                "patient_message_id": message_id,
                "assistant_message_id": context.get("assistant_message_id"),
            },
        })
    return rows


def extract_clinical_facts(visit: dict[str, Any], messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Return concise fact groups with source IDs; never discard transcript evidence."""
    all_patient_messages = [
        message for message in messages
        if message.get("author") in {"Patient", "Caregiver"} and isinstance(message.get("text"), str)
    ]
    # Older voice transcripts can contain assistant playback attributed to the patient.
    # Keep the original transcript, but do not turn an exact echoed prompt into a finding.
    assistant_words = {
        " ".join(str(message.get("text") or "").casefold().split()).strip(" .!?।")
        for message in messages if message.get("author") == "CARETAI"
    }
    def is_suspected_voice_prompt(message: dict[str, Any]) -> bool:
        if visit.get("mode") != "Voice":
            return False
        text = str(message.get("text") or "").strip()
        normalized = " ".join(text.casefold().split()).strip(" .!?।")
        return bool(normalized) and (
            normalized in assistant_words
            or bool(re.match(r"^(?:what|when|where|how|have you|has it|did you|do you|are you|is it|was it|were you|can you|could you)\b[^.!?]*\?\s*$", text, re.I))
        )
    excluded_messages = [message for message in all_patient_messages if is_suspected_voice_prompt(message)]
    excluded_ids = {message.get("id") for message in excluded_messages if isinstance(message.get("id"), str)}
    excluded_texts = {message["text"] for message in excluded_messages}
    patient_messages = [message for message in all_patient_messages if not is_suspected_voice_prompt(message)]
    answer_contexts = _answer_contexts(messages, visit)
    from app.pipeline.question_selection import QUESTION_BY_ID

    symptom_facts: dict[str, dict[str, Any]] = {}
    for message in patient_messages:
        text = message["text"]
        for label, pattern in SYMPTOMS:
            match = pattern.search(text)
            if not match:
                continue
            if label == "Vomiting" and (
                re.search(
                    r"\b(?:feel|feeling|feels)\s+(?:like|as if)\s+(?:i\s+)?(?:throwing up|vomiting)\b",
                    text,
                    re.I,
                )
                or re.search(r"\bblood in (?:the )?vomit\b", text, re.I)
            ):
                continue
            status = _status(text, match)
            message_id = message.get("id")
            sources = list(symptom_facts.get(label, {}).get("source_message_ids", []))
            if isinstance(message_id, str) and message_id not in sources:
                sources.append(message_id)
            current = symptom_facts.get(label)
            corrected = bool(CORRECTION_CUE.search(text))
            if current is None or corrected:
                value = "Denied" if status == "denied" else "Uncertain" if status == "uncertain" else label
                symptom_facts[label] = _clinical_fact(
                    label, value, status, sources, category="clinical_findings", corrected=corrected
                )
            elif current["status"] == status:
                current["source_message_ids"] = sources
            else:
                symptom_facts[label] = _clinical_fact(
                    label, "Conflicting reports", "uncertain", sources, category="clinical_findings"
                )

        context = answer_contexts.get(str(message.get("id") or ""), {})
        question_id = context.get("question_id")
        question_text = str(context.get("source_question") or "")
        if EXPLICIT_DENIAL.search(text) and question_id in {"eye_vision", "eye_appearance"}:
            eye_denials = {
                "eye_vision": ("Blurred vision", "Double vision", "Reduced vision"),
                "eye_appearance": ("Eye redness", "Eye swelling", "Eye discharge", "Watering eyes", "Eye itching", "Light sensitivity"),
            }
            for label in eye_denials[question_id]:
                relevant = {
                    "Blurred vision": r"blurred|blurry vision",
                    "Double vision": r"double vision",
                    "Reduced vision": r"reduced vision",
                    "Eye redness": r"redness",
                    "Eye swelling": r"swelling",
                    "Eye discharge": r"discharge",
                    "Watering eyes": r"watering|watery",
                    "Eye itching": r"itching|itchy",
                    "Light sensitivity": r"light|sensitivity",
                }[label]
                if re.search(relevant, question_text, re.I) and not re.search(relevant, text, re.I):
                    message_id = message.get("id")
                    sources = [message_id] if isinstance(message_id, str) else []
                    symptom_facts[label] = _clinical_fact(
                        label, "Denied", "denied", sources, category="clinical_findings", question_id=question_id
                    )
        if re.search(r"\bno\s+(?:other|additional)\s+symptoms\b|\bwithout\s+(?:any\s+)?other\s+symptoms\b", text, re.I):
            message_id = message.get("id")
            previous = symptom_facts.get("Other associated symptoms", {})
            sources = list(previous.get("source_message_ids", []))
            if isinstance(message_id, str) and message_id not in sources:
                sources.append(message_id)
            symptom_facts["Other associated symptoms"] = _clinical_fact(
                "Other associated symptoms", "Denied", "denied", sources, category="clinical_findings"
            )

    # Use the initial patient statement as the source of truth for Main Concern.
    opening_is_suspect = bool(all_patient_messages and is_suspected_voice_prompt(all_patient_messages[0]))
    first_text = (
        "" if opening_is_suspect else next(
            (message["text"] for message in patient_messages if has_substantive_concern(message["text"])),
            str(visit.get("mainConcern") or ""),
        )
    )
    corrections = (visit.get("review") or {}).get("patientCorrections") or {}
    corrected_concern = next(
        (value for label, value in corrections.items()
         if label.casefold() in {"main concern", "concern", "chief complaint", "chief concern"}
         and isinstance(value, str) and value.strip()),
        None,
    )
    source_concern = corrected_concern if isinstance(corrected_concern, str) else first_text
    chief_concern = extract_main_concern(source_concern)
    if chief_concern == NOT_REPORTED and not opening_is_suspect:
        chief_concern = extract_main_concern(str(visit.get("mainConcern") or ""))
    if chief_concern == NOT_REPORTED:
        chief_concern = NOT_REPORTED
    chief_changed = isinstance(corrected_concern, str) and bool(corrected_concern.strip()) and corrected_concern.strip().casefold() != chief_concern.casefold()
    first_id = next((message.get("id") for message in patient_messages if message.get("text") == first_text and isinstance(message.get("id"), str)), None)
    chief_fact = _clinical_fact(
        "Main Concern", chief_concern, "unknown" if chief_concern == NOT_REPORTED else "reported", [first_id] if first_id else [],
        category="chief_complaint", corrected=chief_changed,
    )

    additional: dict[str, dict[str, Any]] = {}
    unknown: dict[str, dict[str, Any]] = {}
    medication_groups: list[dict[str, Any]] = []
    for item in visit.get("notMentioned") or []:
        if not isinstance(item, dict) or not isinstance(item.get("label"), str):
            continue
        label = item["label"].strip()
        if item.get("question_id") == "patient_review" and any(label.casefold() == symptom.casefold() for symptom, _pattern in SYMPTOMS):
            continue
        raw = str(item.get("value", "Not yet assessed"))
        if item.get("source_message_id") in excluded_ids or raw in excluded_texts:
            unknown[label] = _clinical_fact(label, "Answer needs verification", "unanswered", [], question_id=item.get("question_id"))
            continue
        normalized = " ".join(raw.casefold().split()).strip(" .,!?:;؟")
        source_ids = [
            message.get("id") for message in patient_messages
            if isinstance(message.get("id"), str) and message.get("text") == raw
        ]
        stored_source_id = item.get("source_message_id")
        if isinstance(stored_source_id, str) and stored_source_id not in source_ids:
            source_ids.append(stored_source_id)
        response_status = str(item.get("status", "")).casefold()
        question_id = item.get("question_id") if isinstance(item.get("question_id"), str) else None
        question_id = _canonical_legacy_question_id(question_id, label, str(visit.get("mainConcern") or ""))
        if question_id:
            from app.pipeline.question_selection import QUESTION_BY_ID
            canonical_question = QUESTION_BY_ID.get(question_id)
            if canonical_question and question_id != item.get("question_id"):
                label = canonical_question["label"]
        if question_id is None and isinstance(stored_source_id, str):
            paired_context = answer_contexts.get(stored_source_id, {})
            paired_question_id = paired_context.get("question_id")
            question_id = paired_question_id if isinstance(paired_question_id, str) else None
        stale_value = normalized in _NOT_ASKED_DETAIL or normalized in _UNKNOWN_DETAIL
        if isinstance(stored_source_id, str) and (response_status in {"declined", "unanswered", "not_asked", "unknown", "uncertain"} or stale_value):
            paired_context = answer_contexts.get(stored_source_id, {})
            answer_text = str(paired_context.get("original_wording") or "").strip()
            question = QUESTION_BY_ID.get(question_id) if isinstance(question_id, str) else None
            if answer_text and question:
                resolved_status = _paired_answer_status(question, answer_text)
                raw = answer_text
                normalized = " ".join(raw.casefold().split()).strip(" .,!?:;ØŸ")
                response_status = resolved_status
        if response_status == "declined":
            unknown[label] = _clinical_fact(label, "Patient declined to answer", "declined", source_ids, question_id=question_id)
            continue
        if response_status == "unanswered":
            unknown[label] = _clinical_fact(label, "Asked, but no relevant answer recorded", "unanswered", source_ids, question_id=question_id)
            continue
        if response_status == "not_asked" or normalized in _NOT_ASKED_DETAIL:
            unknown[label] = _clinical_fact(label, "Not yet assessed", "not_asked", source_ids, question_id=question_id)
            continue
        if response_status == "unknown" or normalized in _UNKNOWN_DETAIL or is_unknown_answer(raw):
            unknown[label] = _clinical_fact(label, "Patient does not know", "unknown", source_ids, question_id=question_id)
            continue
        if normalized == "reported in opening statement":
            continue
        if "associated symptom" in label.casefold() or "other symptom" in label.casefold():
            continue
        if any(label.casefold() == symptom.casefold() for symptom, _pattern in SYMPTOMS):
            continue
        if _category_for_label(label) == "additional_information" and any(
            pattern.search(raw) for _, pattern in SYMPTOMS
        ):
            continue
        if question_id == "eye_previous" and re.search(r"\b(?:no|never|first time|not before)\b", raw, re.I):
            label, raw, response_status = "Previous episodes", "None reported", "denied"
        preserve_answer = question_id in {
            "fever_neurologic_warning", "fever_neurologic_clarification",
            "fever_hydration", "fever_impact", "fever_exposure",
            "fever_contacts", "fever_pattern", "fever_previous",
        }
        compact = "Denied" if response_status == "denied" and not preserve_answer else (
            " ".join(raw.split()).strip(" .,!?:;؟") if preserve_answer else _compact_value(label, raw)
        )
        additional[label] = _clinical_fact(
            label,
            compact,
            response_status if response_status in {"reported", "denied"} else (
                "uncertain" if _UNCERTAIN.search(raw) else "reported"
            ),
            source_ids,
            question_id=question_id,
        )

    # Evidence can fill placeholders; each answer is interpreted with its paired prompt.
    for message in patient_messages:
        raw = message["text"]
        message_id = message.get("id") if isinstance(message.get("id"), str) else None
        message_ids = [message_id] if message_id else []
        context = answer_contexts.get(message_id or "", {})
        question_id = context.get("question_id")
        source_question = str(context.get("source_question") or "")
        question_key = str(question_id or "").casefold()
        onset = _onset_value(raw)
        if onset:
            for label in list(unknown):
                if any(term in label.casefold() for term in ("onset", "timeline", "duration", "course")):
                    unknown.pop(label, None)
            if CORRECTION_CUE.search(raw):
                for label in list(additional):
                    if any(term in label.casefold() for term in ("onset", "timeline", "duration", "course")):
                        additional.pop(label, None)
                additional["Timeline"] = _clinical_fact("Timeline", onset, "reported", message_ids, corrected=True, question_id=question_id)
            elif not any(any(term in label.casefold() for term in ("onset", "timeline", "duration", "course")) for label in additional):
                additional["Onset"] = _clinical_fact("Onset", onset, "reported", message_ids, question_id=question_id)

        temperature_context = (
            question_key == "fever_temperature"
            or bool(re.search(r"temperature|thermometer|unit|reading", source_question, re.I))
        )
        temperature = _temperature_value(raw, temperature_context=temperature_context)
        if temperature:
            for label in list(unknown):
                if "temperature" in label.casefold() or _fact_domain(label) == "measured_temperature":
                    unknown.pop(label, None)
            for label in list(additional):
                if "temperature" in label.casefold():
                    additional.pop(label, None)
            additional["Measured temperature"] = _clinical_fact(
                "Measured temperature", temperature, "reported", message_ids,
                category="history_of_present_illness", domain="measured_temperature", question_id=question_id,
                corrected=bool(CORRECTION_CUE.search(raw)),
            )
            if not _temperature_unit_is_explicit(raw):
                unknown["Temperature unit"] = _clinical_fact(
                    "Temperature unit", "Not explicitly specified; confirm if clinically relevant", "unknown",
                    message_ids, category="history_of_present_illness", domain="temperature_unit", question_id=question_id,
                )
            if temperature_context and not re.search(r"\b(?:mild|moderate|severe|severity|felt|feels)\b", raw, re.I):
                unknown["Subjective fever severity"] = _clinical_fact(
                    "Subjective fever severity", "Not yet assessed", "not_asked", [],
                    category="history_of_present_illness", domain="fever_severity", question_id=question_id,
                )

        medication_context = (
            question_key == "common_medications"
            or question_key.endswith("_treatment")
            or bool(re.search(r"\b(?:medicines?|medications?|drugs?|supplements?|dose|taking anything|taken anything|used anything)\b", source_question, re.I))
            or bool(re.search(r"\b(?:medicine|medication|drug|dose|tablet|pill|capsule|syrup|\d+(?:\.\d+)?\s*(?:mg|ml|mcg))\b", raw, re.I))
        )
        medication = _parse_reported_medication(raw) if medication_context else None
        if medication:
            use_description = (
                "Recent medication use for current complaint"
                if question_key.endswith("_treatment") or re.search(r"for (?:the )?(?:fever|this problem|this complaint)", source_question, re.I)
                else "Regular/current use" if re.search(r"\b(?:regularly|every day|daily|take|taking|takes|currently)\b", raw, re.I)
                else "Recent use; regular use not established" if re.search(r"\b(?:took|used|yesterday|this morning|last night)\b", raw, re.I)
                else "Reported medication use"
            )
            for medication_name, medication_amount, _administration_time in _parse_reported_medications(raw):
                detail = {
                    "name": medication_name, "status": "reported", "use": use_description,
                    "amount": medication_amount, "strength": "Unknown", "formulation": "Unknown",
                    "frequency": "Unknown", "response": "Unknown", "source_message_ids": list(message_ids),
                }
                strength_match = re.search(r"\b(?:\d+(?:\.\d+)?\s*mg\s*/\s*\d+(?:\.\d+)?\s*ml|\d+(?:\.\d+)?\s*%|\d+(?:\.\d+)?\s*mcg\s*/\s*ml)\b", raw, re.I)
                formulation_match = re.search(r"\b(?:tablet|pill|capsule|syrup|suspension|liquid|drops?)\b", raw, re.I)
                frequency_match = re.search(r"\b(?:once|twice|daily|every\s+\d+|\d+\s+times?)\b", raw, re.I)
                response_match = re.search(r"\b(?:helped|worked|made a difference|no difference|didn't help|did not help|no relief)\b[^.!?]*", raw, re.I)
                if strength_match:
                    detail["strength"] = strength_match.group(0).strip()
                if formulation_match:
                    detail["formulation"] = formulation_match.group(0).strip().title()
                if frequency_match:
                    detail["frequency"] = frequency_match.group(0).strip()
                if response_match:
                    detail["response"] = response_match.group(0).strip()
                current = next((item for item in medication_groups if medication_name and item.get("name") and item["name"].casefold() == medication_name.casefold()), None)
                if current is None:
                    medication_groups.append(detail)
                else:
                    for field in ("amount", "strength", "formulation", "frequency", "response"):
                        if detail[field] is not None and detail[field] != "Unknown":
                            current[field] = detail[field]
                    if use_description not in current["use"]:
                        current["use"] = f"{current['use']}; {use_description}"
                    current["source_message_ids"] = list(dict.fromkeys([*current["source_message_ids"], *message_ids]))
            medication_name, medication_amount, administration_time_reported = medication
            if medication is not None:
                for label in list(unknown):
                    if _fact_domain(label) == "medication_use" or "medication" in label.casefold() or "medicine" in label.casefold():
                        unknown.pop(label, None)
                use_label = (
                    "Recent medication use for current complaint"
                    if question_key.endswith("_treatment") or re.search(r"for (?:the )?(?:fever|this problem|this complaint)", source_question, re.I)
                    else "Medication use"
                )
                details = [medication_name] if medication_name else ["Medication name not established"]
                if medication_amount:
                    details.append(f"reported amount {medication_amount}")
                additional[use_label] = _clinical_fact(
                    use_label, "; ".join(details), "reported", message_ids,
                    category="medical_background", domain="medication_use", question_id=question_id,
                )
                if medication_name:
                    additional["Medication name"] = _clinical_fact(
                        "Medication name", medication_name, "reported", message_ids,
                        category="medical_background", domain="medication_name", question_id=question_id,
                    )
                if medication_amount:
                    additional["Reported medication amount"] = _clinical_fact(
                        "Reported medication amount", medication_amount, "reported", message_ids,
                        category="medical_background", domain="medication_amount", question_id=question_id,
                    )
                else:
                    unknown["Reported medication amount"] = _clinical_fact(
                        "Reported medication amount", "Not established", "unknown", message_ids,
                        category="medical_background", domain="medication_amount", question_id=question_id,
                    )
                if not medication_name:
                    unknown["Medication name"] = _clinical_fact(
                        "Medication name", "Not established", "unknown", message_ids,
                        category="medical_background", domain="medication_name", question_id=question_id,
                    )
                regular_statement = bool(re.search(r"\b(?:regularly|every day|daily|current regular|regular medication)\b", raw, re.I))
                if not regular_statement:
                    unknown["Regular current medications"] = _clinical_fact(
                        "Regular current medications", "Not established separately from recent use", "unknown", message_ids,
                        category="medical_background", domain="regular_current_medications", question_id=question_id,
                    )
                if not re.search(r"\b\d+(?:\.\d+)?\s*(?:mg\s*/\s*\d+(?:\.\d+)?\s*ml|%|mcg/ml)\b", raw, re.I):
                    unknown["Medication strength/concentration"] = _clinical_fact(
                        "Medication strength/concentration", "Not established", "unknown", message_ids,
                        category="medical_background", domain="medication_strength", question_id=question_id,
                    )
                if not re.search(r"\b(?:tablet|pill|capsule|syrup|suspension|liquid|drops?)\b", raw, re.I):
                    unknown["Medication formulation"] = _clinical_fact(
                        "Medication formulation", "Not established", "unknown", message_ids,
                        category="medical_background", domain="medication_formulation", question_id=question_id,
                    )
                if not re.search(r"\b(?:once|twice|daily|every\s+\d+|\d+\s+times?)\b", raw, re.I):
                    unknown["Medication frequency"] = _clinical_fact(
                        "Medication frequency", "Not established", "unknown", message_ids,
                        category="medical_background", domain="medication_frequency", question_id=question_id,
                    )
                if not administration_time_reported:
                    unknown["Medication administration time"] = _clinical_fact(
                        "Medication administration time", "Not established", "unknown", message_ids,
                        category="medical_background", domain="medication_time", question_id=question_id,
                    )
                if not re.search(r"\b(?:helped|worked|made a difference|no difference|didn't help|did not help|no relief)\b", raw, re.I):
                    unknown["Medication response"] = _clinical_fact(
                        "Medication response", "Not established", "unknown", message_ids,
                        category="medical_background", domain="medication_response", question_id=question_id,
                    )

        allergen = _parse_allergen(raw)
        allergy_reaction = _parse_allergy_reaction(raw)
        allergy_context = bool(
            question_key in {"common_allergies", "allergies"}
            or re.search(r"\ballerg\w*|\breaction\w*|\bexpos(?:ed|ure)\b", source_question, re.I)
            or re.search(r"\ballerg\w*", raw, re.I)
        )
        if allergen:
            for label in list(unknown):
                if _fact_domain(label) == "known_allergies" or "allerg" in label.casefold():
                    unknown.pop(label, None)
            additional["Known allergies"] = _clinical_fact(
                "Known allergies", allergen, "reported", message_ids,
                category="medical_background", domain="known_allergies", question_id=question_id,
            )
            additional["Known allergies"]["confirmation"] = "Patient-reported"
            if allergy_reaction:
                reaction_fact = _clinical_fact(
                    "Allergy reaction", allergy_reaction, "reported", message_ids,
                    category="medical_background", domain="allergy_reaction", question_id=question_id,
                )
                reaction_fact["related_allergy"] = allergen
                additional["Allergy reaction"] = reaction_fact
                unknown.pop("Allergy reaction", None)
            else:
                reaction_fact = _clinical_fact(
                    "Allergy reaction", "Not established", "unknown", message_ids,
                    category="medical_background", domain="allergy_reaction", question_id=question_id,
                )
                reaction_fact["related_allergy"] = allergen
                unknown["Allergy reaction"] = reaction_fact
            if not re.search(r"\b(?:mild|moderate|severe|severity|anaphylaxis)\b", raw, re.I):
                unknown["Allergy severity"] = _clinical_fact(
                    "Allergy severity", "Not established", "unknown", message_ids,
                    category="medical_background", domain="allergy_severity", question_id=question_id,
                )
        elif allergy_reaction and allergy_context:
            reported_allergy = additional.get("Known allergies")
            if reported_allergy and reported_allergy.get("status") in {"reported", "corrected"}:
                reaction_fact = _clinical_fact(
                    "Allergy reaction", allergy_reaction, "reported", message_ids,
                    category="medical_background", domain="allergy_reaction", question_id=question_id,
                )
                reaction_fact["related_allergy"] = reported_allergy["value"]
                additional["Allergy reaction"] = reaction_fact
                unknown.pop("Allergy reaction", None)
        elif re.search(r"\bno\s+(?:known\s+)?allerg(?:y|ies)\b", raw, re.I):
            for label in list(unknown):
                if "allerg" in label.casefold():
                    unknown.pop(label, None)
            additional["Known allergies"] = _clinical_fact(
                "Known allergies", "No known allergies reported", "denied", message_ids,
                category="medical_background", domain="known_allergies", question_id=question_id,
            )

        if question_key == "common_medical_history" or re.search(r"\b(?:usually|generally)\s+(?:a\s+)?healthy\b|\bno known (?:medical )?conditions?\b", raw, re.I):
            if is_unknown_answer(raw):
                unknown["Relevant medical history"] = _clinical_fact(
                    "Relevant medical history", "Patient does not know", "unknown", message_ids,
                    category="medical_background", domain="medical_history", question_id=question_id,
                )
                additional.pop("Relevant medical history", None)
            elif DECLINED_ANSWER.search(raw):
                unknown["Relevant medical history"] = _clinical_fact(
                    "Relevant medical history", "Patient declined to answer", "declined", message_ids,
                    category="medical_background", domain="medical_history", question_id=question_id,
                )
                additional.pop("Relevant medical history", None)
            else:
                for label in list(unknown):
                    if _fact_domain(label) == "medical_history" or "medical history" in label.casefold() or "health history" in label.casefold():
                        unknown.pop(label, None)
                if re.search(r"\b(?:healthy|no known|no relevant|no ongoing|none|no conditions?|no medical history)\b", raw, re.I):
                    history_value = "No known medical conditions reported"
                else:
                    history_value = _normalize_answer(raw)
                additional["Relevant medical history"] = _clinical_fact(
                    "Relevant medical history", history_value, "reported", message_ids,
                    category="medical_background", domain="medical_history", question_id=question_id,
                )

        first_occurrence = bool(re.search(r"\b(?:first time|first occurrence|never had (?:this|it|a similar) before|not happened before)\b", raw, re.I))
        previous_question = question_key.endswith("_previous") or "similar episode" in source_question.casefold()
        if first_occurrence or previous_question and re.search(r"\b(?:no|none|not any|never)\b", raw, re.I):
            for label in list(unknown):
                if _fact_domain(label) == "previous_episodes":
                    unknown.pop(label, None)
            additional["Previous episodes"] = _clinical_fact(
                "Previous episodes", "No previous similar episodes reported", "reported", message_ids,
                category="history_of_present_illness", domain="previous_episodes", question_id=question_id,
            )
        elif previous_question and re.search(r"\b(?:yes|before|previously|similar episode)\b", raw, re.I):
            for label in list(unknown):
                if _fact_domain(label) == "previous_episodes":
                    unknown.pop(label, None)
            additional["Previous episodes"] = _clinical_fact(
                "Previous episodes", _normalize_answer(raw), "reported", message_ids,
                category="history_of_present_illness", domain="previous_episodes", question_id=question_id,
            )

        if _is_none_of_options(raw):
            options = [
                item for item in _question_options(source_question)
                if item.casefold() != chief_concern.casefold()
            ]
            if options:
                for symptom in options:
                    symptom_facts[symptom] = _clinical_fact(
                        symptom, "Denied", "denied", message_ids,
                        category="clinical_findings", domain=f"symptom_{symptom.casefold().replace(' ', '_')}", question_id=question_id,
                    )
                if question_key.endswith(("_associated", "_warning_signs", "_neurologic_warning")):
                    for label in list(additional):
                        if additional[label].get("question_id") == question_id:
                            additional.pop(label, None)
                    for label in list(unknown):
                        if (
                            label in options
                            or label.casefold() in source_question.casefold()
                            or label.casefold() in {"associated symptoms", "warning signs"}
                            or unknown[label].get("question_id") == question_id
                        ):
                            unknown.pop(label, None)
            elif source_question and re.search(r"symptom", source_question, re.I):
                additional["Other associated symptoms"] = _clinical_fact(
                    "Other associated symptoms", "No additional associated symptoms reported", "denied", message_ids,
                    category="clinical_findings", domain="associated_symptoms", question_id=question_id,
                )
            else:
                unknown["Response scope"] = _clinical_fact(
                    "Response scope", "Meaning is unclear without identifiable options", "uncertain", message_ids,
                    category="clinical_findings", domain="ambiguous_response_scope", question_id=question_id,
                )

        symptom_options = [
            symptom for symptom in _question_options(source_question)
            if symptom.casefold() != chief_concern.casefold()
        ]
        for symptom in symptom_options:
            pattern = next((pattern for label, pattern in SYMPTOMS if label == symptom), None)
            if pattern is not None and pattern.search(raw):
                continue
            if symptom in symptom_facts:
                continue
            if is_unknown_answer(raw):
                unknown[symptom] = _clinical_fact(
                    symptom, "Patient does not know", "unknown", message_ids,
                    category="clinical_findings", domain=f"symptom_{symptom.casefold().replace(' ', '_')}", question_id=question_id,
                )
            elif DECLINED_ANSWER.search(raw):
                unknown[symptom] = _clinical_fact(
                    symptom, "Patient declined to answer", "declined", message_ids,
                    category="clinical_findings", domain=f"symptom_{symptom.casefold().replace(' ', '_')}", question_id=question_id,
                )
            elif _is_global_symptom_denial(raw):
                symptom_facts[symptom] = _clinical_fact(
                    symptom, "Denied", "denied", message_ids,
                    category="clinical_findings", domain=f"symptom_{symptom.casefold().replace(' ', '_')}", question_id=question_id,
                )
                unknown.pop(symptom, None)
            elif is_uncertain_answer(raw):
                symptom_facts[symptom] = _clinical_fact(
                    symptom, "Uncertain", "uncertain", message_ids,
                    category="clinical_findings", domain=f"symptom_{symptom.casefold().replace(' ', '_')}", question_id=question_id,
                )
                unknown.pop(symptom, None)
            else:
                unknown[symptom] = _clinical_fact(
                    symptom, "Asked, but not established in this partial response", "unanswered", message_ids,
                    category="clinical_findings", domain=f"symptom_{symptom.casefold().replace(' ', '_')}", question_id=question_id,
                )

    for hpi_fact in _hpi_facts(patient_messages, answer_contexts):
        source_id = next(iter(hpi_fact.get("source_message_ids", [])), None)
        paired_context = answer_contexts.get(source_id or "", {})
        paired_question_id = paired_context.get("question_id")
        if isinstance(paired_question_id, str):
            key = paired_question_id.casefold()
            matching_labels = {
                "onset": {"onset"},
                "location": {"location"},
                "pattern": {"frequency", "pattern"},
                "severity": {"severity"},
                "character": {"character"},
                "progression": {"progression"},
            }
            suffix = next((name for name in matching_labels if key.endswith(f"_{name}")), None)
            if suffix and hpi_fact["label"].casefold() in matching_labels[suffix]:
                from app.pipeline.question_selection import QUESTION_BY_ID

                question = QUESTION_BY_ID.get(paired_question_id)
                if suffix == "pattern" and question:
                    hpi_fact["label"] = question["label"]
                hpi_fact["question_id"] = paired_question_id
                hpi_fact["domain"] = paired_question_id
        if isinstance(paired_question_id, str) and source_id and any(
            fact.get("question_id") == paired_question_id
            and source_id in fact.get("source_message_ids", [])
            and fact.get("status") in {"reported", "denied", "corrected", "uncertain"}
            for fact in additional.values()
        ):
            # Keep the exact paired answer already recovered from the patient-facing card.
            continue
        additional[hpi_fact["label"]] = hpi_fact
        match_terms = {
            "onset": ("onset", "timeline", "duration", "course"),
            "pattern": ("pattern", "frequency"),
            "location": ("location",),
            "character": ("character",),
            "severity": ("severity", "impact"),
            "progression": ("progression", "course"),
            "aggravating factors": ("aggravat", "trigger"),
            "relieving factors": ("reliev",),
        }.get(hpi_fact["label"].casefold(), ())
        for existing_label in list(additional):
            if any(term in existing_label.casefold() for term in match_terms):
                additional.pop(existing_label, None)
        additional[hpi_fact["label"]] = hpi_fact
        for missing_label in list(unknown):
            if any(term in missing_label.casefold() for term in match_terms):
                unknown.pop(missing_label, None)

    # Re-normalize key answers against their paired, possibly AI-authored question.
    for message in patient_messages:
        message_id = message.get("id") if isinstance(message.get("id"), str) else None
        context = answer_contexts.get(message_id or "", {})
        question_id = context.get("question_id")
        if not isinstance(question_id, str):
            continue
        raw = message["text"]
        key = question_id.casefold()
        hpi_label = next((label for suffix, label in (
            ("_onset", "Onset"), ("_location", "Location"), ("_pattern", "Pattern"),
            ("_frequency", "Frequency"), ("_progression", "Progression"),
        ) if key.endswith(suffix)), None)
        if hpi_label:
            paired_fact = additional.get(hpi_label)
            if paired_fact and message_id in paired_fact.get("source_message_ids", []):
                paired_fact["question_id"] = question_id
                paired_fact["domain"] = question_id
                for alias in list(additional):
                    if alias != hpi_label and additional[alias].get("question_id") == question_id:
                        additional.pop(alias, None)

        normalized_fact: dict[str, Any] | None = None
        if key == "severity" or key.endswith("_severity"):
            severity = _severity_value(raw)
            if severity:
                normalized_fact = _clinical_fact(
                    "Severity", severity, "uncertain" if _UNCERTAIN.search(raw) else "reported",
                    [message_id] if message_id else [], category="history_of_present_illness",
                    domain=question_id, question_id=question_id,
                    corrected=bool(CORRECTION_CUE.search(raw)),
                )
        elif key.endswith("_character"):
            character = _character_value(raw)
            if character:
                label = "Cough character" if key.startswith("cough_") else "Character"
                normalized_fact = _clinical_fact(
                    label, character, "uncertain" if _UNCERTAIN.search(raw) else "reported",
                    [message_id] if message_id else [], category="history_of_present_illness",
                    domain=question_id, question_id=question_id,
                    corrected=bool(CORRECTION_CUE.search(raw)),
                )

        if normalized_fact:
            target_label = normalized_fact["label"]
            for label in list(additional):
                if additional[label].get("question_id") == question_id and label != target_label:
                    additional.pop(label, None)
            for label in list(unknown):
                if unknown[label].get("question_id") == question_id:
                    unknown.pop(label, None)
            additional[target_label] = normalized_fact

        medication_question = key == "common_medications" or key.endswith("_treatment")
        if medication_question:
            parsed = _parse_reported_medication(raw)
            parsed_name = parsed[0] if parsed else None
            has_named_medication = bool(parsed and (parsed[1] or parsed_name and parsed_name.casefold() not in {"anything", "nothing", "none", "no"}))
            no_medication = bool(
                EXPLICIT_DENIAL.search(raw)
                or re.search(r"\b(?:not taking anything|taking nothing|no medications?|no medicines?|nothing at all)\b", raw, re.I)
            )
            if no_medication and not has_named_medication:
                for label in list(additional):
                    if message_id in additional[label].get("source_message_ids", []) and (
                        additional[label].get("domain") == "medication_use"
                        or additional[label].get("question_id") == question_id
                    ):
                        additional.pop(label, None)
                for label in list(unknown):
                    if message_id in unknown[label].get("source_message_ids", []) and (
                        unknown[label].get("question_id") == question_id
                        or unknown[label].get("domain") in {"medication_use", "medication_name", "medication_amount"}
                    ):
                        unknown.pop(label, None)
                label = "Recent medication use for current complaint" if key.endswith("_treatment") else "Current medicines"
                additional[label] = _clinical_fact(
                    label, "None reported", "denied", [message_id] if message_id else [],
                    category="medical_background", domain="medication_use", question_id=question_id,
                )

        if key == "common_allergies" and not _parse_allergen(raw) and EXPLICIT_DENIAL.search(raw):
            for label in list(unknown):
                if unknown[label].get("question_id") == question_id or "allerg" in label.casefold():
                    unknown.pop(label, None)
            additional["Known allergies"] = _clinical_fact(
                "Known allergies", "No known allergies reported", "denied", [message_id] if message_id else [],
                category="medical_background", domain="known_allergies", question_id=question_id,
            )

    # A source-linked answer takes precedence over stale legacy missing-status rows.
    # Only recover the exact adaptive-question field; never let one answer fill sibling details.
    for missing_label, missing_fact in list(unknown.items()):
        if missing_fact.get("status") not in {"not_asked", "unanswered", "unknown", "declined"}:
            continue
        question_id = missing_fact.get("question_id")
        question = QUESTION_BY_ID.get(question_id) if isinstance(question_id, str) else None
        if not question or missing_label.casefold().strip() != question["label"].casefold().strip():
            continue
        source_ids = list(missing_fact.get("source_message_ids", []))
        contexts = [
            (source_id, answer_contexts[source_id])
            for source_id in source_ids
            if source_id not in excluded_ids and source_id in answer_contexts and answer_contexts[source_id].get("question_id") == question_id
        ]
        if not contexts:
            contexts = [
                (source_id, context)
                for source_id, context in answer_contexts.items()
                if source_id not in excluded_ids and context.get("question_id") == question_id
            ]
        if len(contexts) != 1:
            continue
        source_id, context = contexts[0]
        answer_text = str(context.get("original_wording") or "").strip()
        if not answer_text:
            continue
        response_status = _paired_answer_status(question, answer_text)
        answer_source_ids = [source_id] if source_id else source_ids
        existing_fact = next((fact for fact in [*symptom_facts.values(), *additional.values()] if (
            fact.get("question_id") == question_id
            and source_id in fact.get("source_message_ids", [])
            and fact.get("status") not in {"not_asked", "unanswered", "unknown", "declined"}
        )), None)
        if existing_fact:
            unknown.pop(missing_label, None)
            continue
        if response_status in {"reported", "denied", "uncertain"}:
            if _category_for_label(question["label"]) == "clinical_findings":
                continue
            value = _compact_value(question["label"], answer_text)
            additional[question["label"]] = _clinical_fact(
                question["label"], value, response_status, answer_source_ids,
                category=_category_for_label(question["label"]),
                domain=question_id, question_id=question_id,
            )
            unknown.pop(missing_label, None)
        elif response_status == "unknown":
            unknown[missing_label] = _clinical_fact(
                question["label"], "Patient does not know", "unknown", answer_source_ids,
                category=_category_for_label(question["label"]), domain=question_id, question_id=question_id,
            )
        elif response_status == "declined":
            unknown[missing_label] = _clinical_fact(
                question["label"], "Patient declined to answer", "declined", answer_source_ids,
                category=_category_for_label(question["label"]), domain=question_id, question_id=question_id,
            )
        else:
            unknown[missing_label] = _clinical_fact(
                question["label"], "Asked, but no relevant answer recorded", "unanswered", answer_source_ids,
                category=_category_for_label(question["label"]), domain=question_id, question_id=question_id,
            )

    # Prefer canonical labels when legacy question aliases represent one clinical domain.
    canonical_domain_labels = {
        "medical_history": "Relevant medical history",
        "previous_episodes": "Previous episodes",
        "known_allergies": "Known allergies",
    }
    for domain, canonical_label in canonical_domain_labels.items():
        if canonical_label in additional:
            for label in list(additional):
                if label != canonical_label and additional[label].get("domain") == domain:
                    additional.pop(label, None)

    # A reported fact and an alias placeholder for the same clinical domain cannot coexist.
    established_domains = {
        item.get("domain")
        for item in [*symptom_facts.values(), *additional.values()]
        if item.get("status") in {"reported", "denied", "corrected"}
    }
    for missing_label in list(unknown):
        if unknown[missing_label].get("domain") in established_domains:
            unknown.pop(missing_label, None)

    # A directly reported symptom must not also appear as an unknown domain.
    known_symptoms = {name.casefold() for name in symptom_facts}
    for missing_label in list(unknown):
        normalized_label = missing_label.casefold()
        if any(name in normalized_label for name in known_symptoms if name != chief_concern.casefold()):
            unknown.pop(missing_label, None)
        elif any(term in normalized_label for term in ("associated symptom", "other symptom")) and any(
            name != chief_concern.casefold() for name in known_symptoms
        ):
            unknown.pop(missing_label, None)
        elif any(term in normalized_label for term in ("warning sign", "neurologic")) and any(
            term in known_symptoms for term in ("neck stiffness", "visual changes", "weakness", "confusion", "fainting")
        ):
            unknown.pop(missing_label, None)

    for label, correction_value in corrections.items():
        if not isinstance(correction_value, str) or not correction_value.strip():
            continue
        lower = label.casefold().strip()
        symptom_name = next((name for name, pattern in SYMPTOMS if lower == name.casefold() or pattern.search(label)), None)
        if symptom_name:
            source_ids = list(symptom_facts.get(symptom_name, {}).get("source_message_ids", []))
            normalized_correction = correction_value.strip().casefold().strip(" .,!?:;")
            if _is_global_symptom_denial(correction_value) or EXPLICIT_DENIAL.search(correction_value):
                symptom_facts[symptom_name] = _clinical_fact(symptom_name, "Denied", "denied", source_ids, category="clinical_findings", corrected=True)
                unknown.pop(symptom_name, None)
            elif is_uncertain_answer(correction_value):
                symptom_facts[symptom_name] = _clinical_fact(symptom_name, "Uncertain", "uncertain", source_ids, category="clinical_findings", corrected=True)
                unknown.pop(symptom_name, None)
            elif is_unknown_answer(correction_value) or normalized_correction in {"not yet asked", "not yet assessed", "unknown"}:
                symptom_facts.pop(symptom_name, None)
                unknown[symptom_name] = _clinical_fact(symptom_name, "Patient does not know" if is_unknown_answer(correction_value) else "Not yet assessed", "unknown" if is_unknown_answer(correction_value) else "not_asked", source_ids, category="clinical_findings", corrected=True)
            elif DECLINED_ANSWER.search(correction_value):
                symptom_facts.pop(symptom_name, None)
                unknown[symptom_name] = _clinical_fact(symptom_name, "Patient declined to answer", "declined", source_ids, category="clinical_findings", corrected=True)
            else:
                symptom_facts[symptom_name] = _clinical_fact(symptom_name, symptom_name, "corrected", source_ids, category="clinical_findings", corrected=True)
                unknown.pop(symptom_name, None)
            continue
        if lower.startswith("medication name") or re.fullmatch(r"medication \d+ name", lower):
            index_match = re.match(r"medication (\d+) name", lower)
            medication_index = int(index_match.group(1)) - 1 if index_match else 0
            if 0 <= medication_index < len(medication_groups):
                medication_item = medication_groups[medication_index]
                old_name = medication_item.get("name")
                medication_item["name"] = _normalize_answer(correction_value)
                medication_item["corrected"] = True
                label_for_name = "Medication name" if medication_index == 0 else f"Medication {medication_index + 1} name"
                if label_for_name in additional:
                    additional[label_for_name] = _clinical_fact(label_for_name, medication_item["name"], "corrected", additional[label_for_name].get("source_message_ids", []), category="medical_background", domain="medication_name", corrected=True)
                for use_fact in additional.values():
                    if use_fact.get("domain") == "medication_use" and isinstance(old_name, str) and old_name:
                        use_fact["value"] = use_fact["value"].replace(old_name, medication_item["name"])
                        use_fact["normalized_value"] = use_fact["value"]
                unknown.pop("Medication name", None)
            continue
        if lower in {"reported symptoms", "symptoms"}:
            if correction_value.strip().casefold() in {"no specific symptom extracted", "not reported", "not provided", "not yet assessed"}:
                continue
            chosen = [name for name, pattern in SYMPTOMS if pattern.search(correction_value)]
            existing = {name for name, item in symptom_facts.items() if item["status"] in {"reported", "corrected"}}
            if set(chosen) != existing:
                for name in list(symptom_facts):
                    if symptom_facts[name]["status"] in {"reported", "corrected"} and name not in chosen:
                        symptom_facts.pop(name)
                for name in chosen:
                    symptom_facts[name] = _clinical_fact(name, name, "corrected", [], category="clinical_findings", corrected=True)
            continue
        if lower in {"denied symptoms", "symptoms denied"}:
            if correction_value.strip().casefold() in {"no explicit symptom denials recorded", "not reported", "not provided", "not yet assessed"}:
                continue
            chosen = [name for name, pattern in SYMPTOMS if pattern.search(correction_value)]
            existing = {name for name, item in symptom_facts.items() if item["status"] == "denied"}
            if set(chosen) != existing:
                for name in chosen:
                    symptom_facts[name] = _clinical_fact(name, "Denied", "corrected", [], category="clinical_findings", corrected=True)
            continue
        target = "Timeline" if "timeline" in lower or "onset" in lower or "duration" in lower else label
        if "concern" in lower or "chief complaint" in lower or "chief concern" in lower:
            continue
        if target == "Timeline":
            temporal_terms = ("onset", "timeline", "duration", "course")
            for missing_label in list(unknown):
                if any(term in missing_label.casefold() for term in temporal_terms):
                    unknown.pop(missing_label, None)
            for existing_label in list(additional):
                if any(term in existing_label.casefold() for term in temporal_terms):
                    additional.pop(existing_label, None)
        if "additional information" in lower and correction_value.strip().casefold() in {"no additional details extracted", "not reported", "not provided"}:
            continue
        if "other unknown" in lower and correction_value.strip().casefold() in {"no other missing information listed", "no additional unknown fields recorded"}:
            continue
        if correction_value.strip().casefold() in {item.get("value", "").strip().casefold() for item in additional.values()}:
            continue
        existing_fact = next(
            (item for item in [*additional.values(), *unknown.values()] if item["label"].casefold() == target.casefold()),
            None,
        )
        category = existing_fact.get("category") if existing_fact else _category_for_label(target)
        if correction_value.strip().casefold() in {"not yet asked", "not yet assessed"}:
            unknown[target] = _clinical_fact(target, "Not yet assessed", "not_asked", [], category=category)
            additional.pop(target, None)
        elif is_unknown_answer(correction_value) or correction_value.strip().casefold() == "not yet established":
            unknown[target] = _clinical_fact(target, "Patient does not know", "unknown", [], category=category)
            additional.pop(target, None)
        else:
            unknown.pop(target, None)
            additional[target] = _clinical_fact(target, _compact_value(target, correction_value), "corrected", [], category=category, corrected=True)

    reported_symptoms = [item["label"] for item in symptom_facts.values() if item["status"] in {"reported", "corrected"}]
    denied_symptoms = [item["label"] for item in symptom_facts.values() if item["status"] == "denied"]
    uncertain_symptoms = [item["label"] for item in symptom_facts.values() if item["status"] == "uncertain"]

    # Unknown is a first-class status, not a negative finding.
    missing_items = [dict(item) for item in unknown.values()]
    safety = []
    safety_assessments = []
    for message in patient_messages:
        assessment = assess_safety(message["text"], visit.get("language", "English"))
        if assessment.urgent and assessment.matched_sign and assessment.matched_sign not in safety:
            safety.append(assessment.matched_sign)
        if assessment.classification:
            source_id = message.get("id")
            safety_assessments.append({
                "status": assessment.classification,
                "matched_sign": assessment.matched_sign,
                "urgent": assessment.urgent,
                "source_message_ids": [source_id] if isinstance(source_id, str) else [],
            })

    fact_records = [chief_fact, *symptom_facts.values(), *additional.values(), *missing_items]
    for fact in fact_records:
        source_ids = fact.get("source_message_ids", [])
        evidence = [answer_contexts[source_id] for source_id in source_ids if source_id in answer_contexts]
        if evidence:
            fact["original_wording"] = evidence[0]["original_wording"]
            fact["source_question"] = evidence[0]["source_question"]
            fact["question_id"] = fact.get("question_id") or evidence[0]["question_id"]
            fact["evidence_reference"] = {
                "patient_message_id": evidence[0]["patient_message_id"],
                "assistant_message_id": evidence[0]["assistant_message_id"],
            }
            fact["evidence_references"] = [
                {
                    "patient_message_id": item["patient_message_id"],
                    "assistant_message_id": item["assistant_message_id"],
                }
                for item in evidence
            ]
    question_answer_history = _paired_question_answer_history(messages, answer_contexts, fact_records)

    return {
        "chiefConcern": chief_concern,
        "reportedSymptoms": reported_symptoms,
        "deniedSymptoms": denied_symptoms,
        "uncertainSymptoms": uncertain_symptoms,
        "additionalInformation": list(additional.values()),
        "medications": medication_groups,
        "unknownInformation": missing_items,
        "potentialSafetyConcerns": safety,
        "safetyAssessments": safety_assessments,
        "questionAnswerHistory": question_answer_history,
        "facts": fact_records,
    }


def format_clinical_summary(facts: dict[str, Any]) -> str:
    """Render all clinical-summary sections without conflating missing and uncertain data."""
    additional = [item for item in facts.get("additionalInformation", []) if isinstance(item, dict)]
    complaint = facts.get("chiefConcern") or NOT_REPORTED
    reported = list(dict.fromkeys(facts.get("reportedSymptoms", [])))
    denied = list(dict.fromkeys(facts.get("deniedSymptoms", [])))
    uncertain = list(dict.fromkeys(facts.get("uncertainSymptoms", [])))
    unknown = [item for item in facts.get("unknownInformation", []) if isinstance(item, dict)]
    safety = list(dict.fromkeys(facts.get("potentialSafetyConcerns", [])))

    def matching(*terms: str) -> list[str]:
        return [
            f"{item['label']}: {item['value']}"
            for item in additional
            if any(term in item.get("label", "").casefold() for term in terms)
        ]

    history = matching("medical history", "health history", "condition")
    medications = matching("medication", "medicine")
    medication_groups = [item for item in facts.get("medications", []) if isinstance(item, dict)]
    if medication_groups:
        medications = []
        for item in medication_groups:
            name = item.get("name") or "Medication name not established"
            amount = f"reported amount {item['amount']}" if item.get("amount") else "amount: Unknown"
            medications.append(
                f"{name}; {amount}; use: {item.get('use', 'Unknown')}; "
                f"strength: {item.get('strength', 'Unknown')}; formulation: {item.get('formulation', 'Unknown')}; "
                f"frequency: {item.get('frequency', 'Unknown')}; response: {item.get('response', 'Unknown')}"
            )
    allergies = matching("allerg")
    hpi_terms = ("onset", "timeline", "duration", "course", "pattern", "location", "severity", "temperature", "impact", "character", "progression", "aggravat", "reliev", "frequency", "trigger", "episode")
    hpi = [
        f"{item['label']}: {item['value']}"
        for item in additional
        if any(term in item.get("label", "").casefold() for term in hpi_terms)
        and not any(term in item.get("label", "").casefold() for term in ("previous episode", "similar episode", "prior episode"))
    ]
    excluded = set(history + medications + allergies + hpi)
    other_information = [
        f"{item['label']}: {item['value']}"
        for item in additional
        if f"{item['label']}: {item['value']}" not in excluded
        and not str(item.get("domain", "")).startswith("medication_")
    ]

    def bullets(values: list[str], empty: str) -> str:
        return "\n".join(f"- {value}" for value in values) if values else f"- {empty}"

    unknown_lines = [f"{item['label']}: {item['value']}" for item in unknown]
    if uncertain:
        unknown_lines.extend(f"Uncertain report (clarify): {item}" for item in uncertain)
    if not unknown_lines:
        unknown_lines.append("No additional unknown items are recorded; this is not a complete assessment.")
    positive_text = ", ".join(reported) if reported else "none specifically established"
    negative_text = ", ".join(denied) if denied else "none explicitly recorded"
    uncertainty_text = f" Uncertain reports requiring clarification: {', '.join(uncertain)}." if uncertain else ""
    prior_facts = [
        item for item in additional
        if any(term in item.get("label", "").casefold() for term in ("previous episode", "similar episode", "prior episode"))
    ]
    prior_summary = "; ".join(item["value"] for item in prior_facts) if prior_facts else "not yet established"
    hpi_summary = []
    temperature_unit_unknown = any(item.get("domain") == "temperature_unit" for item in unknown)
    for item in additional:
        label = item.get("label", "").casefold()
        if any(term in label for term in hpi_terms) and not any(term in label for term in ("previous episode", "similar episode", "prior episode")):
            value = item["value"]
            if item.get("domain") == "measured_temperature" and temperature_unit_unknown:
                value = f"{value} (unit not confirmed)"
            hpi_summary.append(f"{item['label']}: {value}")
    history_summary = "; ".join(item["value"] for item in additional if "medical history" in item.get("label", "").casefold() or "condition" in item.get("label", "").casefold()) or "not yet obtained"
    medication_summary = "; ".join(medications) or "not yet obtained"
    allergy_summary = "; ".join(item["value"] for item in additional if "allerg" in item.get("label", "").casefold()) or "not yet obtained"
    unknown_summary = "; ".join(unknown_lines) if unknown_lines else "none recorded"
    safety_summary = (
        "; ".join(f"Matched: {item}; follow the safety response in the conversation" for item in safety)
        if safety else "No configured emergency phrase matched; this limited screen does not rule out an emergency"
    )

    return "\n".join([
        "Main Concern:",
        f"{complaint}.",
        "",
        "History of Present Illness:",
        bullets(hpi, "Onset and course not yet established."),
        "",
        "Positive Findings:",
        bullets(reported, "No specific positive symptom extracted."),
        "",
        "Relevant Negative Findings:",
        bullets(denied, "No explicit relevant symptom denials recorded."),
        "",
        "Relevant Medical History:",
        bullets(history, "Not yet obtained."),
        "",
        "Previous Episodes:",
        bullets([item["value"] for item in prior_facts], "Not yet established."),
        "",
        "Current Medications:",
        bullets(medications, "Not yet obtained."),
        "",
        "Known Allergies:",
        bullets(allergies, "Not yet obtained."),
        "",
        "Additional Information:",
        bullets(other_information, "No other additional information recorded."),
        "",
        "Information Not Yet Known:",
        bullets(unknown_lines, "No additional unknown items recorded."),
        "",
        "Potential Safety Concerns:",
        bullets([f"Deterministic screen matched: {item}. Follow the safety response in the original conversation." for item in safety], "No configured emergency phrase matched; this limited screen does not rule out an emergency."),
        "",
        "Summary for Doctor Review:",
        f"- Primary concern: {complaint}",
        f"- Current symptom course: {'; '.join(hpi_summary) or 'Not yet established'}",
        f"- Prior episodes: {prior_summary}",
        f"- Positive findings: {positive_text}",
        f"- Explicit denials: {negative_text}",
        f"- Relevant history: {history_summary}",
        f"- Medications: {medication_summary}",
        f"- Allergies: {allergy_summary}",
        f"- Clarifications pending: {unknown_summary}",
        f"- Safety screen: {safety_summary}",
        "- Unknowns are not negative findings. Verify source wording and patient corrections; this is an organizational summary, not a diagnosis or treatment recommendation.",
    ])

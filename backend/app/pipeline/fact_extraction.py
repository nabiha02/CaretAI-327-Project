"""Conservative answer-to-prompt mapping; no cross-topic NLP inference."""

from dataclasses import dataclass
import re
from typing import Any

from app.pipeline.conversation_summary import has_substantive_concern


UNKNOWN_ANSWERS = {
    "i don't know",
    "i do not know",
    "don't know",
    "do not know",
    "unknown",
    "not provided",
    "not reported",
    "not mentioned",
    "idk",
    "আমি জানি না",
    "জানি না",
}
CORRECTION_CUE = re.compile(
    r"\b(actually|correction|i meant|what i meant|that was wrong|to correct myself)\b",
    re.IGNORECASE,
)
_PREFILLED_PATTERNS = {
    "onset": re.compile(
        r"\b(?:for\s+(?:(?:about|around)\s+)?(?:a\s+)?(?:few|several|couple(?:\s+of)?|"
        r"one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+(?:hours?|days?|weeks?|months?|years?)|"
        r"(?:started|began)\s+(?:about\s+)?(?:today|yesterday|last\s+(?:night|week|month|year)|"
        r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:hours?|days?|weeks?|months?|years?)\s+ago))\b",
        re.IGNORECASE,
    ),
    "other_details": re.compile(r"\bno\s+(?:other|additional)\s+symptoms\b", re.IGNORECASE),
    "medications": re.compile(r"\b(?:no\s+(?:current\s+)?(?:medications?|medicines?)|not\s+taking\s+any\s+(?:medications?|medicines?))\b", re.IGNORECASE),
    "allergies": re.compile(r"\bno\s+(?:known\s+)?allerg(?:y|ies)\b", re.IGNORECASE),
    "prior_episode": re.compile(r"\b(?:first\s+time\s+(?:this\s+)?(?:has\s+)?happened|never\s+had\s+(?:this|it)\s+before)\b", re.IGNORECASE),
}
UNCERTAIN_CONTEXT = re.compile(r"\b(?:maybe|possibly|perhaps|not sure|unsure|uncertain|might be|could be|can't tell|cannot tell)\b", re.IGNORECASE)
NOT_RELEVANT_ANSWER = re.compile(
    r"\b(?:not relevant|doesn't apply|does not apply|not applicable|not related|n/?a)\b",
    re.IGNORECASE,
)
DECLINED_ANSWER = re.compile(
    r"\b(?:prefer not to|rather not|don't want to (?:share|say|answer|discuss)|"
    r"do not want to (?:share|say|answer|discuss)|not comfortable (?:sharing|answering|discussing)|"
    r"declin(?:e|ed) to (?:answer|provide|share)|won't say)\b|বলতে চাই না",
    re.IGNORECASE,
)
EXPLICIT_DENIAL = re.compile(
    r"^\s*(?:no\b|none\b|neither\b|never\b|not any of (?:them|those|these|the above)\b|none of (?:them|those|these|the above)\b|not taking\b|"
    r"i (?:am not taking|['’]m not taking|do not take|don't take|take no|take nothing|have no|do not have|don't have|haven't had|have never had)|"
    r"there (?:is|are) no\b|no known\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ExtractedFact:
    question_id: str | None
    question_key: str | None
    label: str | None
    raw_text: str
    value: str
    unknown: bool
    possible_correction: bool
    covered_fact_ids: tuple[str, ...]
    response_status: str


def is_unknown_answer(text: str) -> bool:
    normalized = " ".join(text.casefold().strip().split()).strip(" .,!?:;؟")
    return normalized in UNKNOWN_ANSWERS or bool(re.search(
        r"\b(?:i don't know|i do not know|don't know|do not know|idk|"
        r"can't remember|cannot recall|no idea)\b|আমি জানি না|জানি না",
        normalized,
        re.IGNORECASE,
    ))


def is_uncertain_answer(text: str) -> bool:
    return bool(UNCERTAIN_CONTEXT.search(text))


def extract_reliable_prefilled_facts(text: str) -> dict[str, str]:
    """Recognize only explicit, narrow phrases already supplied in the main concern."""
    if UNCERTAIN_CONTEXT.search(text):
        return {}
    found: dict[str, str] = {}
    for fact_id, pattern in _PREFILLED_PATTERNS.items():
        match = pattern.search(text)
        if match:
            found[fact_id] = match.group(0)
    return found


def _answer_matches_domain(question_id: str, text: str) -> bool:
    """Avoid treating an unrelated reply as evidence that a clinical domain was explored."""
    value = text.casefold()
    no_answer = re.search(
        r"\b(?:no|none|neither|not at all|no symptoms|no other symptoms|"
        r"haven't noticed|have not noticed|not experiencing any|"
        r"not any of (?:them|those|these|the above)|none of (?:them|those|these|the above))\b",
        value,
    )
    patterns = {
        "throat_swallowing": r"\b(?:swallow(?:ing)?|saliva|spit|liquids?|drink(?:ing)?|painful|no difficulty|no problem)\b|(?:গিলতে|লালা|পানি)",
        "throat_onset": r"\b(?:since|for|started|began|today|yesterday|last night|this morning|(?:\d+|one|two|three|four|five|a few|several)\s+(?:hours?|days?|weeks?)\s+ago)\b|(?:গতকাল|আজ|দিন ধরে)",
        "throat_associated": r"\b(?:fever|cough|rash|symptoms?|headache|earache|runny nose)\b|(?:জ্বর|কাশি|লক্ষণ)",
        "throat_severity": r"\b(?:mild|moderate|severe|\d{1,2}\s*(?:/|out of)\s*10)\b|^\s*(?:10|[0-9])\s*[.!]?\s*$",
        "throat_previous": r"\b(?:before|previous|previously|never|first time|similar|again|no)\b|(?:আগে|প্রথম|না)",
        "severity": r"\b(?:mild|moderate|severe|\d{1,2}\s*(?:/|out of)\s*10|intensity|severity)\b",
        "eye_onset": r"\b(?:since|for|started|began|today|yesterday|last night|this morning|\d+\s+(?:hours?|days?|weeks?)\s+ago)\b",
        "eye_laterality": r"\b(?:left|right|both|one)\s+eyes?\b|^\s*(?:left|right|both)\s*[.!]?\s*$",
        "eye_vision": r"\b(?:blurred|blurry|double|reduced|loss of) vision\b",
        "eye_injury": r"\b(?:injur(?:y|ed)|hit|chemical|contact lenses?|contacts?)\b",
        "eye_severity": r"\b(?:mild|moderate|severe|\d{1,2}\s*(?:/|out of)\s*10)\b|^\s*(?:(?:about|around|roughly|approximately|maybe|it is|it's)\s+)?(?:10|[0-9]|zero|one|two|three|four|five|six|seven|eight|nine|ten)(?:\s*(?:/|out of)\s*(?:10|ten))?[.!]?\s*$",
        "eye_appearance": r"\b(?:redness|red eye|swelling|discharge|watering|watery|itching|light sensitivity|sensitivity to light|gritty|foreign[- ]body)\b",
        "eye_character": r"\b(?:aching|sharp|burning|gritty|scratchy|throbbing|pressure|twist(?:ing)?|cramp(?:ing)?|stabbing|gripping|squeezing)\b",
        "eye_associated": r"\b(?:headache|nausea|vomit|fever|symptoms?)\b",
        "eye_previous": r"\b(?:before|previous|previously|never|first time|similar|again|no)\b",
        "fever_onset": r"\b(?:since|for|started|began|today|yesterday|last night|this morning|\d+\s+(?:hours?|days?|weeks?)\s+ago)\b",
        "fever_temperature": r"\b(?:temperature|temp|measured|reading|thermometer|\d{2,3}(?:\.\d+)?\s*°?\s*(?:c|celsius|f|fahrenheit|degrees?)?)\b",
        "fever_associated": r"\b(?:headache|nausea|vomit|cough|rash|chills?|body aches?|sweating|fatigue|diarrh|pain|symptoms?)\b",
        "fever_pattern": r"\b(?:constant|intermittent|comes and goes|every\s+(?:hour|day|night|morning)|once|twice|several times|getting better|improving|getting worse|worsening|stayed the same|unchanged|same)\b",
        "fever_neurologic_warning": r"\b(?:neck stiffness|stiff neck|confusion|confused|disorient(?:ed|ation)|drowsiness|breathing|shortness of breath|danger|warning signs?)\b",
        "fever_neurologic_clarification": r"\b(?:neck stiffness|stiff neck|confusion|confused|disorient(?:ed|ation)|drowsiness|breathing|shortness of breath|warning signs?)\b",
        "fever_hydration": r"\b(?:drink(?:ing)?|fluids?|urinat(?:e|ing)|urine|dehydrat(?:ed|ion))\b",
        "fever_impact": r"\b(?:daily activities|usual activities|work|sleep|eating|function(?:ing)?|affect(?:ed|ing)?|impact|no effect|not affecting)\b",
        "fever_exposure": r"\b(?:travel(?:led|ed)?|trips?|expos(?:ure|ed))\b",
        "fever_contacts": r"\b(?:sick|ill|unwell|contacts?|family|coworkers?)\b",
        "headache_onset": r"\b(?:since|for|started|began|today|yesterday|last night|this morning|sudden|gradual|\d+\s+(?:hours?|days?|weeks?)\s+ago)\b",
        "headache_location": r"\b(?:temples?|forehead|back of (?:my )?head|one side|both sides|behind (?:my )?eyes|left|right)\b",
        "headache_character": r"\b(?:throbs?|throbbing|pressure|sharp|dull|ache|aching|pulsing|band-like|twist(?:ing)?|cramp(?:ing)?|stabbing|burning|gripping|squeezing|gnawing)\b",
        "headache_severity": r"\b(?:mild|moderate|severe|\d{1,2}\s*(?:/|out of)\s*10|intensity|severity)\b|^\s*(?:(?:about|around|roughly|approximately|maybe|it is|it's|the pain is)\s+)?(?:10|[0-9]|zero|one|two|three|four|five|six|seven|eight|nine|ten)(?:\s*(?:/|out of)\s*(?:10|ten))?[.!]?\s*$",
        "headache_impact": r"\b(?:sleep|work|school|study|daily activities|usual activities|function|activity)\b",
        "headache_associated": r"\b(?:nausea|vomit|light|sound|vision|sensitivity|sensitive|symptoms?)\b",
        "headache_warning_signs": r"\b(?:weakness|numbness|confusion|fainting|neck stiffness|stiff neck|sudden|unusually severe|warning signs?)\b",
        "abdominal_onset": r"\b(?:since|for|started|began|today|yesterday|last night|this morning|\d+\s+(?:hours?|days?|weeks?)\s+ago)\b",
        "abdominal_location": r"\b(?:upper|lower|left|right|middle|center|centre|around (?:my )?(?:belly button|navel)|near (?:my )?(?:navel|belly button)|side)\b",
        "abdominal_severity": r"\b(?:mild|moderate|severe|\d{1,2}\s*(?:/|out of)\s*10|intensity|severity|how bad|hurts? a lot|quite painful|not too bad)\b|^\s*(?:(?:about|around|roughly|approximately|maybe|it is|it's|the pain is|pain is)\s+)?(?:10|[0-9]|zero|one|two|three|four|five|six|seven|eight|nine|ten)(?:\s*(?:/|out of)\s*(?:10|ten))?[.!]?\s*$",
        "abdominal_character": r"\b(?:sharp|dull|cramp(?:ing)?|burning|aching|pressure|stabbing|twist(?:ing)?|turning|gripping|squeezing|gnawing|throbbing|pulsing|knot[- ]like)\b",
        "abdominal_pattern": r"\b(?:constant|intermittent|comes and goes|pattern)\b",
        "abdominal_duration": r"\b(?:episode|each time|lasts? (?:for )?\d+|\d+\s*(?:minutes?|hours?))\b",
        "abdominal_associated": r"\b(?:vomit|nausea|diarrh|constipat|bowel|stool|digestive|symptoms?)\b",
        "abdominal_warning_signs": r"\b(?:blood|fainting|rapidly worsening|worsening quickly|warning signs?)\b",
        "cough_onset": r"\b(?:since|for|started|began|today|yesterday|last night|this morning|(?:\d+|one|two|three|four|five|a few|several)\s+(?:hours?|days?|weeks?)\s+ago)\b",
        "cough_breathing": r"\b(?:breath|breathing|wheez|winded|shortness of breath)\b",
        "cough_associated": r"\b(?:fever|chest discomfort|chest pain|sore throat|throat is sore|rash|fatigue|symptoms?)\b",
        "cough_character": r"\b(?:dry|mucus|phlegm|productive|night|pattern)\b",
        "cough_warning_signs": r"\b(?:blood|coughing blood|rapidly worsening|breathing getting worse|warning signs?)\b",
        "chest_onset": r"\b(?:since|for|started|began|today|yesterday|last night|this morning|\d+\s+(?:hours?|days?|weeks?)\s+ago|episode)\b",
        "chest_character": r"\b(?:pressure|tight|ache|aching|sharp|dull|burning|heavy|comes and goes|activity|rest|breathing|position)\b",
        "chest_associated": r"\b(?:breath|sweat|nausea|dizz|symptoms?|spreading|radiat)\b",
        "chest_warning_signs": r"\b(?:breath|sweat|nausea|dizz|spreading|radiat|warning signs?)\b",
        "mental_feelings": r"\b(?:anxious|anxiety|overwhelmed|sad|depressed|stress|panic|afraid|difficult|important|feelings?)\b",
        "mental_safety": r"\b(?:danger|safe|harm|hurt|suicid|thoughts?|immediate)\b",
        "mental_function": r"\b(?:sleep|work|school|study|relationship|daily|activities|function|affected)\b",
        "fever_previous": r"\b(?:before|previous|previously|never|first time|similar episode|again|no)\b",
        "headache_previous": r"\b(?:before|previous|previously|never|first time|similar headache|again|no)\b",
        "abdominal_previous": r"\b(?:before|previous|previously|never|first time|similar pain|again|no)\b",
        "cough_previous": r"\b(?:before|previous|previously|never|first time|similar cough|again|no)\b",
        "chest_previous": r"\b(?:before|previous|previously|never|first time|similar discomfort|again|no)\b",
        "common_medical_history": r"\b(?:condition|history|hospital|surgery|operation|diagnos|health|no|none|asthma|diabetes|hypertension|cancer|heart|lung)\b",
        "common_medications": r"\b(?:medicine|medication|drug|supplement|taking|took|taken|used|dose|tablet|pill|mg|ml|none|nothing|no|not taking|paracetamol|acetaminophen|ibuprofen)\b",
        "common_allergies": r"\b(?:allerg|sensitivity|reaction|penicillin|latex|none|no known|no)\b",
    }
    pattern = patterns.get(question_id)
    if pattern is None:
        return True
    if re.fullmatch(r"\s*(?:yes|yeah|yep|correct|i do|i have)[.!\s]*", value) and question_id in {
        "eye_vision", "eye_injury", "eye_appearance", "eye_previous",
        "fever_neurologic_clarification",
        "common_medical_history", "common_medications", "common_allergies",
    }:
        return True
    if no_answer and question_id in {
        "fever_associated", "fever_neurologic_warning", "headache_associated",
        "headache_warning_signs", "abdominal_associated", "abdominal_warning_signs",
        "cough_breathing", "cough_associated", "cough_warning_signs",
        "chest_associated", "chest_warning_signs", "mental_safety",
        "fever_previous", "headache_previous", "abdominal_previous",
        "cough_previous", "chest_previous", "eye_vision", "eye_injury",
        "eye_appearance", "eye_previous", "common_medical_history",
        "common_medications", "common_allergies", "fever_neurologic_clarification",
        "fever_hydration", "fever_contacts", "throat_associated", "throat_previous",
    }:
        return True
    return bool(re.search(pattern, value))


def extract_fact(question: dict[str, str] | None, text: str) -> ExtractedFact:
    """Tie text only to the prompt that elicited it; never infer unrelated topics."""
    unknown = is_unknown_answer(text)
    declined = bool(DECLINED_ANSWER.search(text))
    not_relevant = bool(NOT_RELEVANT_ANSWER.search(text))
    uncertain = bool(UNCERTAIN_CONTEXT.search(text)) and not unknown
    matches_domain = bool(question and _answer_matches_domain(question["id"], text))
    covered = bool(question and not unknown and not declined and not uncertain and not not_relevant and matches_domain)
    if question and question.get("key") == "mainConcern":
        covered = covered and has_substantive_concern(text)
    response_status = (
        "unknown" if unknown else "declined" if declined
        else "not_relevant" if not_relevant else "uncertain" if uncertain
        else "unanswered" if question and not matches_domain
        else "denied" if EXPLICIT_DENIAL.search(text) else "reported"
    )
    return ExtractedFact(
        question_id=question["id"] if question else None,
        question_key=question["key"] if question else None,
        label=question["label"] if question else None,
        raw_text=text,
        value=text,
        unknown=unknown,
        possible_correction=bool(CORRECTION_CUE.search(text)),
        covered_fact_ids=(question["fact_id"],) if question and covered else (),
        response_status=response_status,
    )


def apply_fact(
    visit: dict[str, Any],
    fact: ExtractedFact,
    source_message_id: str | None = None,
) -> dict[str, Any]:
    """Build storage updates while preserving the reply exactly in the transcript."""
    details = [dict(item) for item in (visit.get("notMentioned") or [])]
    if fact.label is not None:
        matching = next((item for item in details if (
            item.get("question_id") == fact.question_id
            or item.get("label") == fact.label
        )), None)
        if matching is None:
            matching = {"label": fact.label}
            details.append(matching)
        matching.update({
            "label": fact.label,
            "value": fact.value,
            "question_id": fact.question_id,
            "status": fact.response_status,
        })
        if source_message_id:
            matching["source_message_id"] = source_message_id

    updates: dict[str, Any] = {
        "notMentioned": details,
        "quotes": [*(visit.get("quotes") or []), fact.raw_text],
        "reportedInformation": [*(visit.get("reportedInformation") or []), fact.raw_text],
    }
    if not fact.unknown and fact.question_key is not None and (fact.question_key == "onset" or fact.question_key.endswith("_onset")):
        updates["onset"] = fact.raw_text
    if not fact.unknown and fact.question_key is not None and (fact.question_key == "pattern" or fact.question_key.endswith("_pattern")):
        updates["pattern"] = fact.raw_text
    if fact.question_key == "mainConcern" and not fact.unknown and has_substantive_concern(fact.raw_text):
        updates["mainConcern"] = fact.raw_text
    return updates


def apply_reliable_prefilled_facts(
    visit: dict[str, Any],
    text: str,
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Record narrowly recognized facts volunteered outside their matching prompt."""
    extracted = extract_reliable_prefilled_facts(text)
    if not extracted:
        return {}, ()

    from app.pipeline.question_selection import QUESTION_BY_ID

    details = [dict(item) for item in (visit.get("notMentioned") or [])]
    updates: dict[str, Any] = {}
    for fact_id, value in extracted.items():
        question = QUESTION_BY_ID.get(fact_id)
        if question is None:
            continue
        label = question["label"]
        current = next((item for item in details if item.get("label") == label), None)
        if current is None:
            details.append({"label": label, "value": value})
        elif str(current.get("value", "")).casefold() in {
            "not yet asked", "not provided yet", "not provided", "not reported",
            "not mentioned", "unknown", "patient/caregiver said they do not know",
        }:
            current["value"] = value
        if fact_id == "onset" and visit.get("onset") in {None, "", "Not provided yet", "Not reported"}:
            updates["onset"] = value
    updates["notMentioned"] = details
    return updates, tuple(extracted)

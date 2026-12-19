"""Conservative keyword safety checks; not diagnosis or clinical triage."""

from dataclasses import dataclass
import re


_URGENT_SIGNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("breathing difficulty", re.compile(r"\b(?:can't breathe|cannot breathe|unable to breathe|difficulty breathing|breathing difficulty|trouble breathing|shortness of breath|gasping for air|problem(?:s)?\s+(?:of|with)\s+breathing)\b", re.I)),
    ("chest pain or pressure", re.compile(r"\b(?:chest\s+(?:pain|pressure|tightness)|pain\s+in (?:my|the|his|her|their) chest)\b", re.I)),
    ("possible stroke warning sign", re.compile(r"\b(?:face drooping|one[- ]sided weakness|weakness on one side|slurred speech|sudden confusion)\b", re.I)),
    ("unresponsiveness", re.compile(r"\b(?:unconscious|unresponsive|not waking up|cannot be woken)\b", re.I)),
    ("severe bleeding", re.compile(r"\b(?:severe bleeding|heavy bleeding|bleeding (?:won't|will not|doesn't|does not) stop)\b", re.I)),
    ("ongoing seizure", re.compile(r"\b(?:having a seizure|seizure is happening|seizure won't stop|seizure will not stop)\b", re.I)),
    ("severe allergic reaction", re.compile(r"\b(?:throat (?:is )?swelling|tongue (?:is )?swelling|severe allergic reaction|anaphylaxis)\b", re.I)),
    ("unable to swallow saliva", re.compile(r"\b(?:can't|cannot|can not|unable to) (?:even )?swallow (?:(?:my own |my |their |his |her |own )?(?:saliva|spit)|anything|at all)\b", re.I)),
    ("sudden vision loss", re.compile(r"\b(?:sudden(?:ly)?\s+(?:vision loss|loss of vision|cannot see)|suddenly went blind|lost vision suddenly)\b", re.I)),
    ("chemical eye exposure", re.compile(r"\b(?:chemical(?:s)? (?:got|splashed|splashed into|went) (?:in|into) (?:my )?eye|chemical exposure to (?:my )?eye)\b", re.I)),
    ("penetrating eye injury", re.compile(r"\b(?:object (?:is )?(?:stuck|embedded) in (?:my )?eye|something pierced (?:my )?eye|punctured (?:my )?eye)\b", re.I)),
    ("breathing difficulty", re.compile(r"(?:শ্বাস নিতে কষ্ট|শ্বাসকষ্ট|শ্বাস নিতে পারছি না|শ্বাস নিতে পারছে না|শ্বাস নিতে পারি না|দম নিতে পারছি না|নিঃশ্বাস নিতে পারছি না)", re.I)),
    ("chest pain or pressure", re.compile(r"(?:বুকে ব্যথা|বুক ব্যথা)", re.I)),
    ("unresponsiveness", re.compile(r"(?:অজ্ঞান|সাড়া দিচ্ছে না|সাড়া দিচ্ছে না)", re.I)),
    ("severe bleeding", re.compile(r"(?:প্রচুর রক্তপাত|রক্তপাত বন্ধ হচ্ছে না)", re.I)),
    ("ongoing seizure", re.compile(r"(?:খিঁচুনি হচ্ছে|খিঁচুনি থামছে না)", re.I)),
    ("severe allergic reaction", re.compile(r"(?:গলা ফুলে|জিহ্বা ফুলে)", re.I)),
    ("unable to swallow saliva", re.compile(r"(?:নিজের )?লালা গিলতে পারছি না|(?:নিজের )?লালা গিলতে পারছে না", re.I)),
)
_NEGATION_BEFORE = re.compile(
    r"\b(?:no|not|never|deny|denies|denied|without|don't|do not|doesn't|does not|"
    r"hasn't|has not|isn't|is not|can't|cannot)\b(?:[\s,]+[\w'-]+){0,12}[\s,]*$",
    re.I,
)
_NEGATIVE_CONTRAST = re.compile(r"\b(?:but|however|although|yet|except|actually|rather)\b", re.I)
_UNCERTAIN_CONTEXT = re.compile(r"\b(?:not sure|unsure|uncertain|maybe|possibly|perhaps|might be|could be|don't know|do not know)\b", re.I)
_NEGATION_AFTER_BN = re.compile(r"^\s*(?:নেই|না|নাই|হয়নি|হয়নি)")
_SELF_HARM_IDEATION = re.compile(
    r"\b(?:thinking about (?:hurting|harming) myself|thoughts? (?:of|about) (?:hurting|harming) myself|"
    r"suicidal thoughts?|thoughts? about suicide|self[- ]harm thoughts?|"
    r"(?:want|wish) to (?:hurt|harm|kill) myself|(?:want|wish) to die)\b",
    re.I,
)
_SELF_HARM_PLAN = re.compile(
    r"\b(?:plan(?:ning)? to (?:kill|hurt|harm) myself|plan to end my life|plan to take my life|"
    r"intend(?:ing)? to (?:kill|hurt|harm) myself|going to kill myself|about to hurt myself)\b",
    re.I,
)
_SELF_HARM_ATTEMPT = re.compile(
    r"\b(?:suicide attempt|attempted suicide|tried to (?:kill|harm) myself|"
    r"(?:recently\s+)?(?:hurt|harmed|cut) myself|self[- ]harmed|self[- ]harm)\b",
    re.I,
)
_BN_SELF_HARM = re.compile(
    r"(?:নিজেকে (?:মেরে ফেলতে|হত্যা করতে|আঘাত করতে|ক্ষতি করতে) চাই|আত্মহত্যা করতে চাই|নিজের জীবন শেষ করতে চাই|মরে যেতে চাই)",
    re.I,
)
_BN_SELF_HARM_DENIAL = re.compile(r"(?:চাই না|ভাবছি না|ইচ্ছা নেই|ইচ্ছে নেই|করব না|করবো না)")
_SELF_SAFETY_UNCERTAIN = re.compile(
    r"\b(?:don't know|do not know|not sure|unsure|uncertain|can't promise|cannot promise|"
    r"can't tell|cannot tell)\b[^.!?;]{0,90}\b(?:keep myself safe|stay safe|safe from myself|"
    r"harm myself|hurt myself|whether i can stay safe)\b",
    re.I,
)
_HISTORICAL_CUE = re.compile(
    r"\b(?:used to|previously|formerly|in the past|historically|history of|years? ago|"
    r"months? ago|last year|when i was younger|no longer|not anymore)\b",
    re.I,
)
_HISTORICAL_VAGUE_THOUGHTS = re.compile(
    r"\b(?:used to|previously|formerly|in the past|historically|years? ago|months? ago|last year)"
    r"[^.!?;]{0,80}\b(?:those|such|suicidal|self[- ]harm)?\s*thoughts?\b|"
    r"\b(?:those|such) thoughts?\b[^.!?;]{0,80}\b(?:no longer|not anymore|in the past)\b",
    re.I,
)
_CURRENT_CORRECTION = re.compile(
    r"\b(?:but|however|although|yet)\b[^.!?;]{0,80}\b(?:not anymore|no longer|not now|"
    r"don't anymore|do not anymore|stopped thinking)\b",
    re.I,
)
_RECENT_TIME = re.compile(
    r"\b(?:right now|currently|today|this morning|this afternoon|tonight|last night|yesterday|"
    r"recently|in the last \d+ days?|within the last (?:few|several|\d+) days?)\b",
    re.I,
)


@dataclass(frozen=True)
class SafetyAssessment:
    urgent: bool
    matched_sign: str | None = None
    response: str | None = None
    classification: str | None = None


def _negation_context(text: str, start: int) -> str:
    prefix = text[max(0, start - 160):start]
    sentence_boundary = max(prefix.rfind(mark) for mark in ".;!?\n")
    prefix = prefix[sentence_boundary + 1:]
    contrasts = list(_NEGATIVE_CONTRAST.finditer(prefix))
    return prefix[contrasts[-1].end():] if contrasts else prefix


def _is_negated(text: str, start: int, end: int) -> bool:
    prefix = _negation_context(text, start)
    if _UNCERTAIN_CONTEXT.search(prefix):
        return False
    if _NEGATION_BEFORE.search(prefix):
        return True
    suffix = text[end:end + 16]
    return bool(_NEGATION_AFTER_BN.search(suffix))


def _historical(text: str, start: int, end: int) -> bool:
    context = text[max(0, start - 100):min(len(text), end + 80)]
    return bool(_HISTORICAL_CUE.search(context))


def _urgent_assessment(
    classification: str,
    sign: str = "immediate self-harm risk",
    language: str = "English",
) -> SafetyAssessment:
    return SafetyAssessment(
        urgent=True, matched_sign=sign, response=_urgent_response(language), classification=classification
    )


def _urgent_response(language: str = "English") -> str:
    if language == "বাংলা":
        return (
            "জরুরি নিরাপত্তা বার্তা: আপনার বার্তায় জরুরি লক্ষণের ইঙ্গিত থাকতে পারে। "
            "এটি এখন ঘটলে, স্থানীয় জরুরি নম্বরে কল করুন বা এখনই নিকটস্থ জরুরি বিভাগে যান। "
            "এই চ্যাট জরুরি অবস্থা মূল্যায়ন করতে পারে না—উত্তরের জন্য অপেক্ষা করবেন না।"
        )
    return (
        "Urgent safety note: your message may describe an emergency warning sign. "
        "If this is happening now, call your local emergency number or go to the nearest "
        "emergency department now. This chat cannot assess emergencies; do not wait for a reply here."
    )


def assess_safety(text: str, language: str = "English") -> SafetyAssessment:
    """Classify current, denied, historical, and unresolved safety information."""
    if _SELF_SAFETY_UNCERTAIN.search(text):
        return _urgent_assessment("uncertain", "unresolved self-harm safety concern", language)

    for match in _BN_SELF_HARM.finditer(text):
        if not _BN_SELF_HARM_DENIAL.search(text[match.start():match.end() + 18]):
            return _urgent_assessment("current_self_harm_thoughts", language=language)

    for match in _SELF_HARM_PLAN.finditer(text):
        if not _is_negated(text, match.start(), match.end()):
            return _urgent_assessment("intent_or_plan", language=language)

    historical_self_harm = False
    for match in _SELF_HARM_ATTEMPT.finditer(text):
        if _is_negated(text, match.start(), match.end()):
            continue
        if _historical(text, match.start(), match.end()) and not _RECENT_TIME.search(text):
            historical_self_harm = True
            continue
        return _urgent_assessment("recent_or_uncertain_attempt", language=language)

    ideation_matches = list(_SELF_HARM_IDEATION.finditer(text))
    for match in ideation_matches:
        if _is_negated(text, match.start(), match.end()):
            continue
        if _historical(text, match.start(), match.end()) and not _RECENT_TIME.search(text):
            historical_self_harm = True
            continue
        if match.end() < len(text) and _CURRENT_CORRECTION.search(text[match.end():]):
            historical_self_harm = True
            continue
        return _urgent_assessment("current_self_harm_thoughts", language=language)

    if historical_self_harm or _HISTORICAL_VAGUE_THOUGHTS.search(text):
        return SafetyAssessment(urgent=False, matched_sign="historical self-harm information", classification="historical")

    denied_self_harm = any(
        _is_negated(text, match.start(), match.end()) for match in ideation_matches
    )
    for sign, pattern in _URGENT_SIGNS:
        for match in pattern.finditer(text):
            # Inability to swallow is already a negative-ability statement. An earlier
            # denial of another symptom must not cancel it (e.g. "no fever and I can't swallow").
            if sign == "unable to swallow saliva" or not _is_negated(text, match.start(), match.end()):
                return SafetyAssessment(
                    urgent=True,
                    matched_sign=sign,
                    response=_urgent_response(language),
                    classification="independent_emergency_warning_sign",
                )

    if denied_self_harm:
        return SafetyAssessment(urgent=False, matched_sign="self-harm thoughts explicitly denied", classification="denied")
    return SafetyAssessment(urgent=False)

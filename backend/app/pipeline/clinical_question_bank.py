"""Clinical reference for complaint-specific adaptive questions.

The domains are candidates and coverage guidance, not a script. CraftX may phrase
or prioritize a different question, and the deterministic fallback asks only one
relevant question at a time.
"""

from __future__ import annotations

import re
from typing import Any


COMMON_DOMAINS: tuple[dict[str, Any], ...] = (
    {
        "id": "common_medical_history",
        "key": "health_history",
        "label": "Relevant medical history",
        "priority": 62,
        "en": "Do you have any ongoing health conditions, major hospital stays or operations, or relevant family health history the doctor should know about?",
        "bn": "ডাক্তারের জানার মতো কোনো চলমান স্বাস্থ্যসমস্যা, হাসপাতালে ভর্তি, অস্ত্রোপচার, বা প্রাসঙ্গিক পারিবারিক স্বাস্থ্য-ইতিহাস আছে কি?",
        "warning_signs": [],
        "documentation": ["Relevant conditions and history, or explicitly not known"],
    },
    {
        "id": "common_medications",
        "key": "medications",
        "label": "Current medicines",
        "priority": 60,
        "en": "Are you taking any medicines or supplements now, or have you used anything for this problem? If so, what was the name and dose, and when was it last taken?",
        "bn": "আপনি কি এখন কোনো ওষুধ বা সাপ্লিমেন্ট নিচ্ছেন, অথবা এই সমস্যার জন্য কিছু নিয়েছেন? নিয়ে থাকলে নাম, মাত্রা, এবং শেষ কখন নিয়েছেন?",
        "warning_signs": [],
        "documentation": ["Medication names as reported, or explicitly not provided"],
    },
    {
        "id": "common_allergies",
        "key": "allergies",
        "label": "Known allergies",
        "priority": 58,
        "en": "Do you have any known medication or other allergies? If so, what happened when you were exposed?",
        "bn": "ওষুধ বা অন্য কিছুর প্রতি পরিচিত অ্যালার্জি আছে কি? থাকলে সংস্পর্শে কী প্রতিক্রিয়া হয়েছিল?",
        "warning_signs": [],
        "documentation": ["Known allergies or sensitivities, or explicitly not known"],
    },
)


def _domain(
    topic: str,
    label: str,
    priority: int,
    question_en: str,
    question_bn: str,
    documentation: tuple[str, ...],
    warning_signs: tuple[str, ...] = (),
    fact_id: str | None = None,
) -> dict[str, Any]:
    return {
        "id": topic,
        "key": topic,
        "label": label,
        "priority": priority,
        "en": question_en,
        "bn": question_bn,
        "warning_signs": list(warning_signs),
        "documentation": list(documentation),
        **({"fact_id": fact_id} if fact_id else {}),
    }


CLINICAL_QUESTION_BANK: dict[str, dict[str, Any]] = {
    "sore_throat": {
        "label": "Sore throat",
        "terms": (r"\bsore throat\b", r"\bthroat (?:pain|ache|hurts?|is sore|is hurting|has been hurting)\b", r"\bpain in (?:my |the )?throat\b", r"গলা(?:র|য়|য়)?\s*ব্যথা"),
        "completion_domains": ("throat_swallowing", "throat_onset", "throat_associated", "throat_previous"),
        "domains": (
            _domain("throat_swallowing", "Swallowing", 105, "How does the throat pain affect swallowing liquids or your saliva?", "গলার ব্যথায় পানি বা নিজের লালা গিলতে কী অসুবিধা হচ্ছে?", ("Ability to swallow liquids and saliva",), ("Unable to swallow saliva",)),
            _domain("throat_onset", "Onset and course", 100, "When did the throat pain begin, and has it changed since then?", "গলার ব্যথা কখন শুরু হয়েছে, এবং এরপর কি বদলেছে?", ("Onset and course",)),
            _domain("throat_associated", "Associated symptoms", 92, "Have you noticed fever, cough, or any other symptoms with the throat pain?", "গলার ব্যথার সঙ্গে জ্বর, কাশি বা অন্য কোনো লক্ষণ হয়েছে কি?", ("Associated symptoms reported or denied",)),
            _domain("throat_severity", "Pain severity", 84, "How severe is the throat pain at its worst?", "গলার ব্যথা সবচেয়ে বেশি হলে কতটা তীব্র?", ("Patient-reported severity",)),
            _domain("throat_previous", "Previous episodes", 64, "Have you had a similar throat problem before?", "আগে কি একই ধরনের গলার সমস্যা হয়েছে?", ("Previous similar episodes",)),
        ),
    },
    "eye_pain": {
        "label": "Eye pain",
        "terms": (r"\beye pain\b", r"\b(?:pain|ache) in (?:my |the )?(?:(?:left|right|both) )?eye\b", r"\b(?:my |the )?eye (?:hurts?|is aching)\b", r"\bocular pain\b", r"\beyeache\b", r"চোখ(?:ের|ে)?\s*ব্যথা"),
        "completion_domains": ("eye_onset", "eye_laterality", "eye_severity", "eye_vision", "eye_injury", "eye_previous"),
        "domains": (
            _domain("eye_onset", "Onset and course", 100, "When did the eye pain begin, and has it changed since then?", "চোখের ব্যথা কখন শুরু হয়েছে, এবং এরপর বদলেছে কি?", ("Onset and course",)),
            _domain("eye_vision", "Vision changes", 99, "Have you noticed blurred, double, or reduced vision in the affected eye?", "আক্রান্ত চোখে ঝাপসা, দ্বৈত, বা কম দৃষ্টি হয়েছে কি?", ("Vision changes explicitly reported or denied",), ("Blurred vision", "Double vision", "Reduced vision")),
            _domain("eye_laterality", "Affected eye", 96, "Which eye is affected: the left, the right, or both?", "কোন চোখে সমস্যা—বাম, ডান, নাকি দুই চোখেই?", ("Eye laterality as reported",)),
            _domain("eye_injury", "Injury and contact lens use", 92, "Was there any eye injury or chemical exposure, and do you wear contact lenses?", "চোখে আঘাত বা রাসায়নিক কিছু লেগেছিল কি, এবং আপনি কি কনট্যাক্ট লেন্স ব্যবহার করেন?", ("Eye injury, exposure, and contact lens use as reported",), ("Eye injury", "Chemical exposure")),
            _domain("eye_severity", "Pain severity", 90, "How severe is the eye pain at its worst?", "চোখের ব্যথা সবচেয়ে বেশি হলে কতটা তীব্র?", ("Patient-reported severity",)),
            _domain("eye_appearance", "Associated eye symptoms", 88, "Have you noticed redness, swelling, discharge, watering, itching, or sensitivity to light?", "চোখ লাল হওয়া, ফোলা, স্রাব, পানি পড়া, চুলকানি, বা আলোতে সংবেদনশীলতা হয়েছে কি?", ("Associated eye symptoms explicitly reported or denied",)),
            _domain("eye_character", "Pain character", 84, "How would you describe the eye pain, such as aching, sharp, burning, or gritty?", "চোখের ব্যথা কেমন—যেমন ব্যথাযুক্ত, ধারালো, জ্বালাপোড়া, বা খচখচে?", ("Pain character as described",)),
            _domain("eye_associated", "Other associated symptoms", 72, "Have you had a headache or any other symptoms along with the eye pain?", "চোখের ব্যথার সঙ্গে মাথাব্যথা বা অন্য কোনো লক্ষণ হয়েছে কি?", ("Other associated symptoms",)),
            _domain("eye_previous", "Previous episodes or eye conditions", 68, "Have you had similar eye pain or any eye condition before?", "আগে কি একই ধরনের চোখের ব্যথা বা চোখের কোনো সমস্যা হয়েছে?", ("Previous episodes and eye conditions",)),
        ),
    },
    "fever": {
        "label": "Fever",
        "terms": (r"\bfever\b", r"\bhigh temperature\b", r"জ্বর"),
        "completion_domains": (
            "fever_onset", "fever_temperature", "fever_associated",
            "fever_neurologic_warning", "fever_previous", "fever_pattern",
            "fever_hydration", "fever_impact", "fever_exposure", "fever_contacts",
        ),
        "domains": (
            _domain("fever_onset", "Onset and duration", 100, "When did the fever begin, and how has it changed?", "জ্বর কখন শুরু হয়েছে, এবং সময়ের সঙ্গে কীভাবে বদলেছে?", ("Onset, duration, and course",)),
            _domain("fever_temperature", "Measured temperature and severity", 96, "Have you measured a temperature? If so, what was the reading, when, and in which unit?", "তাপমাত্রা মেপেছেন কি? মেপে থাকলে কত ছিল, কখন, এবং কোন এককে?", ("Measured value, unit, and time if known",)),
            _domain("fever_associated", "Associated symptoms", 92, "What other symptoms, if any, have occurred along with the fever?", "জ্বরের সঙ্গে আর কোনো লক্ষণ হয়েছে কি?", ("Associated symptoms explicitly reported or denied",)),
            _domain("fever_neurologic_warning", "Warning signs", 90, "With the fever, have you noticed a stiff neck, confusion, unusual difficulty staying awake, or a new breathing problem?", "জ্বরের সঙ্গে ঘাড় শক্ত, বিভ্রান্তি, জেগে থাকতে অস্বাভাবিক কষ্ট, বা নতুন শ্বাসকষ্ট হয়েছে কি?", ("Relevant warning signs explicitly reported or denied",), ("Neck stiffness", "Confusion", "Unusual drowsiness", "Breathing difficulty")),
            _domain("fever_neurologic_clarification", "Warning signs", 105, "I did not get a clear answer about these warning signs. With the fever, have you had confusion, a stiff neck, unusual difficulty staying awake, or a new breathing problem?",  "এই সতর্ক লক্ষণগুলো সম্পর্কে স্পষ্ট উত্তর পাইনি। জ্বরের সঙ্গে বিভ্রান্তি, ঘাড় শক্ত, জেগে থাকতে অস্বাভাবিক কষ্ট, বা নতুন শ্বাসকষ্ট হয়েছে কি?", ("Clarification of warning signs not addressed in the prior answer",), ("Neck stiffness", "Confusion", "Unusual drowsiness", "Breathing difficulty"), "fever_neurologic_warning"),
            _domain("fever_hydration", "Hydration", 78, "Can you drink fluids and urinate about as usual?", "আপনি কি স্বাভাবিকের মতো পানি পান ও প্রস্রাব করতে পারছেন?", ("Fluid intake and urination",)),
            _domain("fever_impact", "Daily impact", 80, "How has the fever affected your usual activities, sleep, work, or eating?", "জ্বর আপনার স্বাভাবিক কাজ, ঘুম, কাজকর্ম বা খাওয়ায় কী প্রভাব ফেলেছে?", ("Daily functional impact as reported",)),

            _domain("fever_previous", "Previous episodes", 66, "Have you had a similar fever or episode like this before?", "আগে কি একই ধরনের জ্বর বা এমন পর্ব হয়েছে?", ("Previous similar episodes",)),
            _domain("fever_pattern", "Pattern and progression", 82, "Has the fever been constant or coming and going, and is it getting better or worse?", "জ্বর কি একটানা থাকে নাকি আসে-যায়, এবং বাড়ছে নাকি কমছে?", ("Pattern and progression as reported",)),
            _domain("fever_treatment", "Medication and response", 74, "Have you taken anything for the fever, and did it make a difference?", "জ্বরের জন্য কিছু খেয়েছেন কি, এবং তাতে কোনো পরিবর্তন হয়েছে?", ("Medication and response as reported",)),
            _domain("fever_exposure", "Travel and exposure", 58, "Have there been any recent trips or relevant exposures you think the doctor should know about?", "সাম্প্রতিক ভ্রমণ বা কোনো প্রাসঙ্গিক সংস্পর্শের কথা ডাক্তারকে জানানো দরকার কি?", ("Relevant travel or exposure history",)),
            _domain("fever_contacts", "Sick contacts", 52, "Has anyone around you been unwell recently?", "সাম্প্রতিক সময়ে আপনার আশেপাশে কেউ অসুস্থ ছিলেন কি?", ("Sick contacts as reported",)),
        ),
    },
    "headache": {
        "label": "Headache",
        "terms": (r"\bheadache\b", r"\bhead\s+ache\b", r"\bmigraine\b", r"\bhead pain\b", r"\b(?:my\s+)?head (?:hurts?|is aching|has been aching)\b", r"মাথাব্যথা", r"মাথা ব্যথা"),
        "completion_domains": ("headache_onset", "headache_character", "headache_associated", "headache_warning_signs", "headache_previous"),
        "domains": (
            _domain("headache_onset", "Onset and course", 100, "When did the headache begin, and was the onset sudden or gradual?", "মাথাব্যথা কখন শুরু হয়েছে—হঠাৎ, নাকি ধীরে ধীরে?", ("Onset and course",)),
            _domain("headache_location", "Location", 95, "Where do you feel the headache most clearly?", "মাথার কোথায় ব্যথা সবচেয়ে বেশি অনুভব করেন?", ("Headache location as described",)),
            _domain("headache_character", "Headache character", 94, "How would you describe the headache, such as throbbing, pressure-like, sharp, or dull?", "মাথাব্যথাটি কেমন—যেমন দপদপ, চাপের মতো, ধারালো, বা ভোঁতা?", ("Headache quality as described",)),
            _domain("headache_severity", "Severity", 85, "How severe is the headache at its worst?", "মাথাব্যথা সবচেয়ে বেশি হলে কতটা তীব্র?", ("Patient-rated severity",)),
            _domain("headache_impact", "Daily impact", 80, "What activities, if any, has the headache affected?", "মাথাব্যথা কোন কোন কাজে প্রভাব ফেলেছে?", ("Functional impact as reported",)),
            _domain("headache_associated", "Associated symptoms", 90, "Have nausea, vomiting, or sensitivity to light or sound occurred with the headache?", "মাথাব্যথার সঙ্গে বমিভাব, বমি, বা আলো/শব্দে অস্বস্তি হয়েছে কি?", ("Associated symptoms explicitly reported or denied",)),
            _domain("headache_visual", "Visual symptoms", 82, "Have you noticed blurred or changed vision with the headache?", "মাথাব্যথার সঙ্গে ঝাপসা বা দৃষ্টির কোনো পরিবর্তন হয়েছে কি?", ("Visual symptoms explicitly reported or denied",)),
            _domain("headache_triggers", "Triggers and aggravating factors", 68, "Have you noticed anything that brings the headache on or makes it better or worse?", "কোনো কিছুতে মাথাব্যথা শুরু, বাড়ে, বা কমে বলে মনে হয়েছে কি?", ("Triggers and relieving or aggravating factors",)),
            _domain("headache_previous", "Previous episodes", 60, "Have you had a similar headache before?", "আগে কি একই ধরনের মাথাব্যথা হয়েছে?", ("Prior episodes as reported",)),
            _domain("headache_warning_signs", "Neurological warning signs", 94, "Have you noticed new weakness, numbness, confusion, fainting, neck stiffness, or a sudden unusually severe headache?", "নতুন দুর্বলতা, অসাড়তা, বিভ্রান্তি, অজ্ঞান হওয়া, ঘাড় শক্ত হওয়া, বা হঠাৎ অস্বাভাবিক তীব্র মাথাব্যথা হয়েছে কি?", ("Relevant neurological warning signs explicitly reported or denied",), ("New weakness", "Numbness", "Confusion", "Fainting", "Neck stiffness", "Sudden unusually severe onset")),
        ),
    },
    "abdominal_pain": {
        "label": "Abdominal pain",
        "terms": (r"\babdominal (?:pain|discomfort)\b", r"\bstomach(?:ache| ache| pain)\b", r"\bbelly pain\b", r"\b(?:my|the) stomach hurts?\b", r"পেটে ব্যথা", r"পেট ব্যথা"),
        "completion_domains": ("abdominal_onset", "abdominal_location", "abdominal_associated", "abdominal_warning_signs", "abdominal_previous"),
        "domains": (
            _domain("abdominal_onset", "Onset and course", 100, "When did the abdominal pain begin, and has it changed since then?", "পেটের ব্যথা কখন শুরু হয়েছে, এবং এরপর বদলেছে কি?", ("Onset and course",)),
            _domain("abdominal_location", "Location", 100, "Where in your abdomen is the pain strongest?", "পেটের কোন অংশে ব্যথা সবচেয়ে বেশি?", ("Location and movement of pain as reported",)),
            _domain("abdominal_severity", "Pain severity", 88, "How severe is the pain at its worst, from 0 to 10 or in your own words?", "ব্যথা সবচেয়ে বেশি হলে কতটা তীব্র—০ থেকে ১০-এর মধ্যে বা নিজের ভাষায়?", ("Patient-reported pain severity",)),
            _domain("abdominal_character", "Pain character", 86, "How would you describe the pain, such as cramping, sharp, aching, or burning?", "ব্যথাটি কেমন—যেমন মোচড়ানো, ধারালো, ব্যথাযুক্ত, বা জ্বালাপোড়া?", ("Pain character as described",)),
            _domain("abdominal_pattern", "Pain pattern", 78, "Is the pain constant, or does it come and go?", "ব্যথা কি একটানা থাকে, নাকি আসে-যায়?", ("Pain pattern and frequency",)),
            _domain("abdominal_duration", "Episode duration", 72, "When the pain comes, how long does each episode usually last?", "ব্যথা এলে প্রতিটি পর্ব সাধারণত কতক্ষণ থাকে?", ("Duration of each pain episode",)),
            _domain("abdominal_associated", "Digestive symptoms", 90, "Have you had vomiting, diarrhea, constipation, or other digestive symptoms with the pain?", "ব্যথার সঙ্গে বমি, ডায়রিয়া, কোষ্ঠকাঠিন্য, বা অন্য হজমের সমস্যা হয়েছে কি?", ("Digestive symptoms explicitly reported or denied",)),
            _domain("abdominal_urinary", "Urinary symptoms", 82, "Have you noticed pain or changes when urinating?", "প্রস্রাবের সময় ব্যথা বা অন্য কোনো পরিবর্তন হয়েছে কি?", ("Urinary symptoms explicitly reported or denied",)),
            _domain("abdominal_previous", "Previous episodes", 64, "Have you had this kind of abdominal pain before?", "আগে কি এ ধরনের পেটব্যথা হয়েছে?", ("Previous similar episodes",)),
            _domain("abdominal_radiation", "Radiation", 64, "Does the pain move or spread to another area?", "ব্যথা কি অন্য কোনো স্থানে ছড়ায়?", ("Pain radiation as reported",)),
            _domain("abdominal_eating", "Relationship with eating", 58, "Does the pain change around meals or after eating?", "খাওয়ার সময় বা পরে ব্যথা বাড়ে বা কমে কি?", ("Relationship with eating",)),
            _domain("abdominal_warning_signs", "Warning signs", 90, "Have you noticed blood in vomit or stool, fainting, or pain that is rapidly worsening?", "বমি বা পায়খানায় রক্ত, অজ্ঞান হওয়া, বা দ্রুত বাড়তে থাকা ব্যথা হয়েছে কি?", ("Relevant warning signs explicitly reported or denied",), ("Blood in vomit or stool", "Fainting", "Rapid worsening")),
        ),
    },
    "cough": {
        "label": "Cough",
        "terms": (r"\bcough(?:ing)?\b", r"কাশি"),
        "completion_domains": ("cough_onset", "cough_breathing", "cough_associated", "cough_warning_signs", "cough_previous"),
        "domains": (
            _domain("cough_onset", "Onset and course", 100, "When did the cough begin, and is it changing?", "কাশি কখন শুরু হয়েছে, এবং এটি কি বদলাচ্ছে?", ("Onset and course",)),
            _domain("cough_character", "Cough character and pattern", 86, "Is the cough dry or producing mucus, and when is it most noticeable?", "কাশি কি শুকনো, নাকি কফ হয়; কখন বেশি হয়?", ("Cough character and pattern",)),
            _domain("cough_breathing", "Breathing symptoms", 98, "Have you noticed shortness of breath, wheezing, or difficulty breathing?", "শ্বাসকষ্ট, শোঁ শোঁ শব্দ, বা শ্বাস নিতে অসুবিধা হয়েছে কি?", ("Breathing symptoms explicitly reported or denied",), ("Shortness of breath", "Wheezing", "Difficulty breathing")),
            _domain("cough_associated", "Associated symptoms", 92, "Have you also had fever, chest discomfort, or another symptom with the cough?", "কাশির সঙ্গে জ্বর, বুকে অস্বস্তি, বা অন্য কোনো লক্ষণ হয়েছে কি?", ("Associated symptoms explicitly reported or denied",)),
            _domain("cough_warning_signs", "Warning signs", 82, "Have you noticed blood when coughing or a rapid worsening of your breathing?", "কাশির সঙ্গে রক্ত বা দ্রুত বাড়তে থাকা শ্বাসকষ্ট হয়েছে কি?", ("Relevant warning signs explicitly reported or denied",), ("Blood when coughing", "Rapidly worsening breathing")),
            _domain("cough_previous", "Previous episodes", 64, "Have you had a similar cough before?", "আগে কি একই ধরনের কাশি হয়েছে?", ("Previous similar episodes",)),
            _domain("cough_impact", "Sleep and daily impact", 72, "How is the cough affecting sleep or usual activities?", "কাশি ঘুম বা দৈনন্দিন কাজে কী প্রভাব ফেলছে?", ("Sleep and functional impact",)),
            _domain("cough_exposure", "Exposure history", 56, "Has there been a recent illness or exposure you think may be relevant?", "সাম্প্রতিক কোনো অসুস্থতা বা সংস্পর্শ প্রাসঙ্গিক বলে মনে হচ্ছে কি?", ("Relevant exposure history",)),
        ),
    },
    "chest_discomfort": {
        "label": "Chest discomfort",
        "terms": (r"\bchest (?:discomfort|pain|pressure|tightness)\b", r"\bdiscomfort in (?:my|the) chest\b", r"\b(?:my|the) chest hurts?\b", r"\bpain in (?:my|the) chest\b", r"বুকে অস্বস্তি", r"বুকে ব্যথা"),
        "completion_domains": ("chest_onset", "chest_character", "chest_associated", "chest_warning_signs", "chest_previous"),
        "domains": (
            _domain("chest_onset", "Onset and course", 100, "When did the chest discomfort begin, and how long does each episode last?", "বুকে অস্বস্তি কখন শুরু হয়েছে, এবং প্রতিবার কতক্ষণ থাকে?", ("Onset and episode duration",)),
            _domain("chest_warning_signs", "Warning signs", 98, "Have you noticed breathlessness, sweating, nausea, dizziness, or discomfort spreading to another area?", "শ্বাসকষ্ট, ঘাম, বমিভাব, মাথা ঘোরা, বা অন্য স্থানে ছড়ানো অস্বস্তি হয়েছে কি?", ("Relevant warning signs explicitly reported or denied",), ("Breathlessness", "Sweating", "Dizziness", "Radiating discomfort")),
            _domain("chest_character", "Character and triggers", 94, "How would you describe the discomfort, and what seems to bring it on or ease it?", "অস্বস্তিটি কেমন, এবং কীসে বাড়ে বা কমে বলে মনে হয়?", ("Character and reported triggers or relief",)),
            _domain("chest_associated", "Associated symptoms", 90, "Have you noticed breathlessness, sweating, nausea, dizziness, or another symptom with it?", "এর সঙ্গে শ্বাসকষ্ট, ঘাম, বমিভাব, মাথা ঘোরা, বা অন্য লক্ষণ হয়েছে কি?", ("Associated symptoms explicitly reported or denied",)),
            _domain("chest_activity", "Activity relationship", 78, "Does the discomfort change with activity, rest, breathing, or position?", "কাজ, বিশ্রাম, শ্বাস নেওয়া, বা ভঙ্গি বদলালে অস্বস্তি বদলায় কি?", ("Activity and position relationship",)),
            _domain("chest_previous", "Previous episodes", 64, "Have you experienced this kind of chest discomfort before?", "আগে কি এ ধরনের বুকে অস্বস্তি হয়েছে?", ("Previous similar episodes",)),
            _domain("chest_severity", "Severity and impact", 74, "How intense is the discomfort, and how does it affect what you can do?", "অস্বস্তি কতটা তীব্র, এবং এটি আপনার কাজে কী প্রভাব ফেলে?", ("Reported severity and impact",)),
        ),
    },
    "mental_health": {
        "label": "Mental health concern",
        "terms": (r"\bmental health\b", r"\banx(?:iety|ious)\b", r"\bdepress(?:ion|ed)\b", r"\bpanic attack\b", r"\bstress(?:ed)?\b", r"\bemotional distress\b", r"মানসিক স্বাস্থ্য", r"উদ্বেগ", r"বিষণ্ণ"),
        "completion_domains": ("mental_feelings", "mental_safety", "mental_function", "mental_previous_care"),
        "domains": (
            _domain("mental_onset", "Onset and course", 84, "When did these feelings or concerns begin, and how have they changed?", "এই অনুভূতি বা উদ্বেগ কখন শুরু হয়েছে, এবং কীভাবে বদলেছে?", ("Onset and course as reported",)),
            _domain("mental_feelings", "Patient's main concern", 100, "What feels most difficult or important for you right now?", "এই মুহূর্তে আপনার কাছে সবচেয়ে কঠিন বা গুরুত্বপূর্ণ কী মনে হচ্ছে?", ("Patient's own concern and priorities",)),
            _domain("mental_function", "Daily functioning", 88, "How have these concerns affected sleep, work or study, relationships, or daily activities?", "এই বিষয়গুলো ঘুম, কাজ বা পড়াশোনা, সম্পর্ক, বা দৈনন্দিন কাজে কী প্রভাব ফেলেছে?", ("Functional impact as reported",)),
            _domain("mental_support", "Support and context", 74, "Who, if anyone, feels supportive or helpful to you at the moment?", "এই মুহূর্তে কে, যদি কেউ থাকেন, আপনাকে সহায়ক বলে মনে হয়?", ("Support and context as reported",)),
            _domain("mental_previous_care", "Relevant history and support", 58, "Have you had similar concerns before or spoken with someone about them?", "আগে কি এমন উদ্বেগ হয়েছে বা এ বিষয়ে কারও সঙ্গে কথা বলেছেন?", ("Prior episodes and care as reported",)),
            _domain("mental_safety", "Immediate safety", 100, "Are you in immediate danger, or thinking about harming yourself or someone else right now?", "আপনি কি এখন তাৎক্ষণিক বিপদে আছেন, বা নিজেকে/অন্য কাউকে আঘাত করার কথা ভাবছেন?", ("Immediate safety concern, if volunteered; deterministic safety response takes priority",), ("Immediate self-harm risk", "Immediate risk to others")),
        ),
    },
}


def matching_complaints(text: str) -> list[str]:
    normalized = text.casefold()
    return [
        key for key, profile in CLINICAL_QUESTION_BANK.items()
        if any(re.search(term, normalized, re.IGNORECASE) for term in profile["terms"])
    ]


def domains_for_concern(text: str) -> list[dict[str, Any]]:
    """Return adaptive candidates, not a required question list."""
    matches = matching_complaints(text)
    domains: list[dict[str, Any]] = []
    seen: set[str] = set()
    for complaint in matches:
        for domain in CLINICAL_QUESTION_BANK[complaint]["domains"]:
            if domain["id"] not in seen:
                domains.append({**domain, "complaint": complaint})
                seen.add(domain["id"])
    if matches:
        domains.extend({**domain, "complaint": "common"} for domain in COMMON_DOMAINS)
    return sorted(domains, key=lambda item: (-item["priority"], item["id"]))


def completion_domain_ids(text: str) -> tuple[str, ...]:
    """Core complaint-specific areas for adequacy checks, independent of question count."""
    complaint_domains = [
        domain_id
        for complaint in matching_complaints(text)
        for domain_id in CLINICAL_QUESTION_BANK[complaint].get("completion_domains", ())
    ]
    if not complaint_domains:
        return ("onset", "other_details", "prior_episode", "health_history", "medications", "allergies")
    return tuple(dict.fromkeys((*complaint_domains, "common_medical_history", "common_medications", "common_allergies")))


def required_question_ids(text: str, unanswered_domain_ids: Any = ()) -> tuple[str, ...]:
    """Include a targeted follow-up only when a compound safety answer was partial."""
    required = list(completion_domain_ids(text))
    unanswered = set(unanswered_domain_ids or ())
    if "fever" in matching_complaints(text) and "fever_neurologic_warning" in unanswered:
        required.append("fever_neurologic_clarification")
    return tuple(dict.fromkeys(required))


def all_question_domains() -> list[dict[str, Any]]:
    """Expose domain objects for persisted-ID lookup and legacy state upgrades."""
    domains = [domain for profile in CLINICAL_QUESTION_BANK.values() for domain in profile["domains"]]
    return [*domains, *COMMON_DOMAINS]


def explicit_coverage_ids(complaint: str, text: str) -> set[str]:
    """Conservatively recognize volunteered facts that make a follow-up redundant."""
    value = text.casefold()
    if re.search(r"\b(?:maybe|possibly|perhaps|might be|could be|not sure|unsure|uncertain)\b", value):
        return set()
    covered: set[str] = set()
    if (
        "sore_throat" in matching_complaints(complaint)
        and re.search(r"\b(?:can|able to) swallow\b", value)
        and re.search(r"\b(?:liquids?|water)\b", value)
        and re.search(r"\b(?:saliva|spit)\b", value)
        and not re.search(r"\b(?:no|not|never|can't|cannot|can not|unable)\b", value)
    ):
        covered.add("throat_swallowing")
    onset = re.search(
        r"\b(?:since\s+(?:yesterday|today|last\s+night|this\s+morning|\d+\s+(?:hours?|days?|weeks?)\s+ago)|"
        r"for\s+(?:about\s+)?(?:\d+|one|two|three|four|five|a\s+few|several)\s+(?:hours?|days?|weeks?)|"
        r"(?:started|began)\s+(?:yesterday|today|last\s+night|this\s+morning|\d+\s+(?:hours?|days?|weeks?)\s+ago))\b|"
        r"(?:গতকাল|আজ|গত রাতে|(?:[০-৯\d]+|এক|দুই|তিন|চার|পাঁচ|ছয়|সাত|কয়েক)\s*(?:দিন|ঘণ্টা|সপ্তাহ|মাস)\s*(?:ধরে|আগে))",
        value,
    )
    if onset:
        for complaint_id in matching_complaints(complaint):
            covered.add({
                "fever": "fever_onset",
                "headache": "headache_onset",
                "abdominal_pain": "abdominal_onset",
                "cough": "cough_onset",
                "chest_discomfort": "chest_onset",
                "eye_pain": "eye_onset",
                "sore_throat": "throat_onset",
                "mental_health": "mental_onset",
            }[complaint_id])
    severity_reported = bool(re.search(
        r"\b(?:mild|moderate|severe|\d{1,2}\s*(?:/|out of)\s*10)\b",
        value,
    ))
    character_reported = bool(re.search(
        r"\b(?:sharp|dull|cramping|burning|throbbing|aching|pressure|dry|productive|mucus|phlegm)\b",
        value,
    ))
    location_reported = bool(re.search(
        r"\b(?:upper|lower|left|right|middle|central)\s+(?:side|abdomen|stomach|belly|quadrant)|"
        r"\b(?:right|left) side\b|\b(?:one|both) sides?\b|\b(?:left|right|both) eyes?\b|\b(?:temples?|forehead|behind (?:my )?eyes|around (?:my )?(?:belly button|navel)|near (?:my )?(?:navel|belly button))\b",
        value,
    ))
    pattern_or_course = bool(re.search(
        r"\b(?:(?:it|the pain|the cough|the fever|the headache|the discomfort|these symptoms?)\s+)?"
        r"(?:is|has been|was|feels?)?\s*(?:constant|intermittent|comes and goes|is getting worse|has worsened|"
        r"is worsening|is improving|is getting better|has stayed the same|is unchanged)\b",
        value,
    ))
    for complaint_id in matching_complaints(complaint):
        severity_domains = {
            "headache": ("headache_severity",),
            "abdominal_pain": ("abdominal_severity",),
            "chest_discomfort": ("chest_severity",),
            "sore_throat": ("throat_severity",),
        }.get(complaint_id, ())
        character_domains = {
            "headache": ("headache_character",),
            "abdominal_pain": ("abdominal_character",),
            "cough": ("cough_character",),
            "chest_discomfort": ("chest_character",),
        }.get(complaint_id, ())
        if severity_reported:
            covered.update(severity_domains)
            if complaint_id == "eye_pain":
                covered.add("eye_severity")
        if character_reported:
            covered.update(character_domains)
            if complaint_id == "eye_pain":
                covered.add("eye_character")
        if location_reported:
            covered.update({
                "headache": ("headache_location",),
                "abdominal_pain": ("abdominal_location",),
            }.get(complaint_id, ()))
            if complaint_id == "eye_pain":
                covered.add("eye_laterality")
        if pattern_or_course:
            covered.update({
                "fever": ("fever_pattern",),
                "headache": (),
                "abdominal_pain": ("abdominal_pattern",),
                "cough": ("cough_character",),
                "chest_discomfort": (),
                "eye_pain": (),
                "sore_throat": (),
                "mental_health": (),
            }[complaint_id])
    if "abdominal_pain" in matching_complaints(complaint) and re.search(
        r"\b(?:each|every) (?:pain )?episode (?:lasts?|takes?)\b|\bepisodes? last (?:about )?\d+\s*(?:minutes?|hours?)\b",
        value,
    ):
        covered.add("abdominal_duration")
    has_temperature = bool(re.search(r"\b(?:temperature|temp(?:erature)?\s*(?:of|was|is|reached))\b|\b\d+(?:\.\d+)?\s*°?\s*(?:c|celsius|f|fahrenheit)\b|\b\d{2,3}(?:\.\d+)?\s*degrees?\b", value))
    if has_temperature and "fever" in matching_complaints(complaint):
        covered.add("fever_temperature")
    if "eye_pain" in matching_complaints(complaint):
        eye_domains = {
            r"\b(?:blurred|blurry|double|reduced|loss of) vision\b": "eye_vision",
            r"\b(?:redness|red eye|swelling|discharge|watering|watery|itching|light sensitivity|sensitivity to light|gritty|foreign[- ]body sensation)\b": "eye_appearance",
            r"\b(?:eye injury|injured my eye|hit (?:my )?eye|chemical exposure|contact lenses?)\b": "eye_injury",
        }
        for pattern, domain_id in eye_domains.items():
            if re.search(pattern, value):
                covered.add(domain_id)
        if re.search(r"\b(?:first time|never (?:had|experienced)|not before|no previous|no history of)\b", value):
            covered.add("eye_previous")
    if re.search(r"\bno\s+(?:other|additional)\s+symptoms\b|\bwithout\s+(?:any\s+)?other\s+symptoms\b", value):
        for complaint_id in matching_complaints(complaint):
            domain_id = {
                "fever": "fever_associated", "headache": "headache_associated",
                "abdominal_pain": "abdominal_associated", "cough": "cough_associated",
                "chest_discomfort": "chest_associated", "mental_health": "mental_function",
                "sore_throat": "throat_associated",
            }.get(complaint_id)
            if domain_id:
                covered.add(domain_id)
    symptom_pattern = (
        r"\b(?:headache|nausea|nauseated|vomit(?:ing)?|cough|shortness of breath|"
        r"difficulty breathing|chest discomfort|chest pain|diarrh(?:ea|oea)|rash|chills?|"
        r"body aches?|muscle aches?|sweating|night sweats|fatigue|weakness|dizziness|"
        r"blurred vision|vision changes?|constipation|painful urination|blood in (?:the )?(?:stool|vomit)|"
        r"wheezing|sore throat|light sensitivity|sensitivity to light|confusion|neck stiffness|fainting)\b|"
        r"(মাথাব্যথা|বমি|কাশি|শ্বাসকষ্ট|ডায়রিয়া|ডায়রিয়া|র‍্যাশ|কাঁপুনি)"
    )
    primary_symptoms = {
        "headache": re.compile(r"^headache$", re.I),
        "cough": re.compile(r"^cough$", re.I),
        "chest_discomfort": re.compile(r"^chest (?:discomfort|pain)$", re.I),
        "sore_throat": re.compile(r"^sore throat$", re.I),
    }
    redundant_associated_symptoms = {
        "cough": re.compile(r"^(?:shortness of breath|difficulty breathing|wheezing)$", re.I),
    }
    for symptom in re.finditer(symptom_pattern, value):
        for complaint_id in matching_complaints(complaint):
            primary = primary_symptoms.get(complaint_id)
            if primary is not None and primary.fullmatch(symptom.group(0)):
                continue
            if complaint_id == "headache" and re.fullmatch(
                r"(?:weakness|numbness|confusion|fainting|neck stiffness)",
                symptom.group(0), re.I,
            ):
                continue
            redundant = redundant_associated_symptoms.get(complaint_id)
            if redundant is not None and redundant.fullmatch(symptom.group(0)):
                continue
            domain_id = {
                "fever": "fever_associated", "headache": "headache_associated",
                "abdominal_pain": "abdominal_associated", "cough": "cough_associated",
                "chest_discomfort": "chest_associated", "mental_health": "mental_function",
            }.get(complaint_id)
            if domain_id:
                covered.add(domain_id)
    if re.search(r"\b(?:upper|lower|left|right|middle|around (?:my )?belly button)\b", value) and "abdominal_pain" in matching_complaints(complaint):
        covered.add("abdominal_location")
    warning_patterns = {
        "fever": ("fever_neurologic_warning", r"\b(?:neck stiffness|stiff neck|confusion|unusual drowsiness|difficulty breathing|shortness of breath)\b"),
        "headache": ("headache_warning_signs", r"\b(?:new weakness|numbness|confusion|fainting|neck stiffness|sudden unusually severe headache)\b"),
        "abdominal_pain": ("abdominal_warning_signs", r"\b(?:blood in (?:the )?(?:stool|vomit)|fainting|rapidly worsening pain)\b"),
        "cough": ("cough_warning_signs", r"\b(?:blood when coughing|rapidly worsening breathing)\b"),
        "chest_discomfort": ("chest_warning_signs", r"\b(?:breathlessness|sweating|nausea|dizziness|discomfort spreading)\b"),
        "eye_pain": ("eye_warning_signs", r"\b(?:sudden vision loss|chemical exposure|penetrating eye injury)\b"),
        "mental_health": ("mental_safety", r"\b(?:suicidal thoughts?|thoughts? of (?:hurting|harming) (?:myself|someone else))\b"),
    }
    for complaint_id in matching_complaints(complaint):
        if complaint_id not in warning_patterns:
            continue
        domain_id, pattern = warning_patterns[complaint_id]
        if re.search(pattern, value):
            covered.add(domain_id)
    if re.search(r"\b(?:medicine|medication|prescription|tablet|pill|paracetamol|acetaminophen|ibuprofen|aspirin|naproxen)\b", value):
        covered.add("common_medications")
        for complaint_id in matching_complaints(complaint):
            treatment_id = {
                "fever": "fever_treatment", "headache": "headache_treatment",
                "abdominal_pain": "abdominal_treatment", "cough": "cough_treatment",
                "chest_discomfort": "chest_treatment", "mental_health": "mental_previous_care",
            }.get(complaint_id)
            if treatment_id:
                covered.add(treatment_id)
    matched = set(matching_complaints(complaint))
    if re.search(r"\b(?:sweating|sweats|chills?)\b", value):
        if "fever" in matched:
            covered.add("fever_associated")
        if "chest_discomfort" in matched and re.search(r"\b(?:sweating|sweats)\b", value):
            covered.add("chest_warning_signs")
    if pattern_or_course:
        if "fever" in matched:
            covered.add("fever_pattern")
        if "abdominal_pain" in matched:
            covered.add("abdominal_pattern")
        if "cough" in matched:
            covered.add("cough_character")
    if re.search(r"\b(?:drink(?:ing)?|fluids?|dehydrat(?:ed|ion))\b", value) and "fever" in matched:
        covered.add("fever_hydration")
    if re.search(r"\b(?:urinat(?:e|ing)|painful urination|urinary)\b", value) and "abdominal_pain" in matched:
        covered.add("abdominal_urinary")
    if re.search(r"\b(?:travel(?:led|ed)?|trips?|expos(?:ure|ed))\b", value):
        if "fever" in matched:
            covered.add("fever_exposure")
        if "cough" in matched:
            covered.add("cough_exposure")
    if re.search(r"\b(?:sick contacts?|(?:someone|anyone|anybody|people|family|coworkers?)\b[^.!?]{0,60}\b(?:sick|ill|unwell)|(?:sick|ill|unwell)\b[^.!?]{0,60}\b(?:family|coworkers?|contacts?))\b", value):
        if "fever" in matched:
            covered.add("fever_contacts")
    if re.search(r"\b(?:sleep|work|school|study|daily activities|usual activities|function|affect(?:ed|ing)?|impact)\b", value):
        if "fever" in matched:
            covered.add("fever_impact")
        if "headache" in matched:
            covered.add("headache_impact")
        if "cough" in matched:
            covered.add("cough_impact")
        if "mental_health" in matched:
            covered.add("mental_function")
    if re.search(r"\b(?:left|right|upper|lower|middle|around (?:my )?belly button|near (?:my )?navel)\b", value) and "abdominal_pain" in matching_complaints(complaint):
        covered.add("abdominal_location")
    if re.search(r"\b(?:vision|visual|blurred|blurry|light sensitivity|sensitivity to light)\b", value) and "headache" in matching_complaints(complaint):
        covered.add("headache_visual")
    if re.search(r"\ballerg(?:y|ies|ic)\b", value):
        covered.add("common_allergies")
    return covered

"""Regression tests for adaptive, deterministic local intake behavior."""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline.conversation_summary import derive_main_concern, extract_main_concern
from app.pipeline.clinical_facts import _infer_question_id, extract_clinical_facts, format_clinical_summary
from app.pipeline.clinical_question_bank import explicit_coverage_ids
from app.pipeline.draft_generation import build_draft_report
from app.pipeline.fact_extraction import (
    apply_fact,
    extract_fact,
    extract_reliable_prefilled_facts,
    is_unknown_answer,
)
from app.pipeline.intake_state import IntakeState, MAX_QUESTIONS
from app.pipeline.question_deduplication import is_semantic_duplicate
from app.pipeline.question_selection import QUESTION_BY_ID, QUESTIONS, REQUIRED_FACT_IDS, select_next_question
from app.pipeline.safety_checks import assess_safety


class PipelineModuleTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "pipeline.sqlite3"
        self.previous_database_path = os.environ.get("CARETAI_DB_PATH")
        self.previous_ai_enabled = os.environ.get("CARETAI_AI_ENABLED")
        os.environ["CARETAI_DB_PATH"] = str(self.database_path)
        os.environ["CARETAI_AI_ENABLED"] = "false"
        self.client = TestClient(app)
        registered = self.client.post(
            "/auth/register",
            json={"full_name": "Test Patient", "email": "pipeline@example.test", "password": "TestPass123", "role": "patient"},
        )
        if registered.status_code != 201:
            self.client.close()
            raise AssertionError(registered.text)

    def tearDown(self):
        self.client.close()
        if self.previous_database_path is None:
            os.environ.pop("CARETAI_DB_PATH", None)
        else:
            os.environ["CARETAI_DB_PATH"] = self.previous_database_path
        if self.previous_ai_enabled is None:
            os.environ.pop("CARETAI_AI_ENABLED", None)
        else:
            os.environ["CARETAI_AI_ENABLED"] = self.previous_ai_enabled
        self.temp_dir.cleanup()

    def start(self, main_concern="Cough"):
        response = self.client.post("/conversations", json={"main_concern": main_concern})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def answer(self, visit_id, text):
        response = self.client.post(f"/conversations/{visit_id}/messages", json={"text": text})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def read_state(self, visit_id):
        connection = sqlite3.connect(self.database_path)
        try:
            row = connection.execute(
                'SELECT "askedQuestionIds", "coveredFactIds", "safetyEscalated" FROM visits WHERE id = ?',
                (visit_id,),
            ).fetchone()
            self.assertIsNotNone(row)
            return json.loads(row[0]), json.loads(row[1]), bool(row[2])
        finally:
            connection.close()

    def test_voice_echoed_questions_are_not_patient_facts(self):
        prompt = "Have you had fever or a sore throat?"
        messages = [
            {"id": "a0", "author": "CARETAI", "text": "What is your main concern?"},
            {"id": "p0", "author": "Patient", "text": "What is your main concern?"},
            {"id": "a1", "author": "CARETAI", "text": "When did it start?"},
            {"id": "p1", "author": "Patient", "text": "Three days ago."},
            {"id": "a2", "author": "CARETAI", "text": prompt},
            {"id": "p2", "author": "Patient", "text": prompt},
        ]
        visit = {"mode": "Voice", "language": "English", "mainConcern": "What is your main concern?",
                 "notMentioned": [{"label": "Similar episodes", "value": prompt, "source_message_id": "p2", "status": "reported", "question_id": "prior_episode"}], "review": {}}
        facts = extract_clinical_facts(visit, messages)
        self.assertEqual(facts["chiefConcern"], "Not yet reported")
        self.assertNotIn("Fever", facts["reportedSymptoms"])
        self.assertNotIn("Sore throat", facts["reportedSymptoms"])
        self.assertFalse(any(f["value"].startswith("Have you had") for f in facts["additionalInformation"]))
        onset = next(f for f in facts["additionalInformation"] if f["label"] == "Onset")
        self.assertEqual(onset["value"], "Three days ago")
        self.assertEqual(onset["source_message_ids"], ["p1"])
        self.assertTrue(any(f["label"] == "Similar episodes" and f["status"] == "unanswered" for f in facts["unknownInformation"]))
        self.assertEqual(len(facts["questionAnswerHistory"]), 3)  # raw transcript remains visible

    def test_voice_screen_is_ephemeral_and_bilingual(self):
        for text, urgent in [("I cannot breathe", True), ("I have no trouble breathing", False),
                             ("আমার শ্বাস নিতে পারছি না।", True), ("আমার শ্বাসকষ্ট নেই।", False),
                             ("আমি নিজেকে মেরে ফেলতে চাই।", True), ("আমি নিজেকে মেরে ফেলতে চাই না।", False)]:
            with self.subTest(text=text):
                result = self.client.post("/conversations/safety-screen", json={"text": text})
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json()["urgent"], urgent)
        db = sqlite3.connect(self.database_path)
        try:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM visits").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)
        finally:
            db.close()

    def test_bangla_voice_and_chat_reuse_opening_and_eye_context(self):
        for mode in ("Voice", "Chat"):
            result = self.client.post("/conversations", json={"main_concern": "আমার পাঁচ দিন ধরে কাশি হচ্ছে।", "language": "বাংলা", "mode": mode})
            self.assertEqual(result.status_code, 201)
            self.assertNotIn("কখন শুরু", result.json()["next_question"])
            eye = self.client.post("/conversations", json={"main_concern": "আমার ডান চোখে ব্যথা হচ্ছে।", "language": "বাংলা", "mode": mode})
            self.assertEqual(eye.status_code, 201)
            self.assertIn("চোখ", eye.json()["next_question"])

    def test_followup_uses_owned_history_without_copying_it_into_current_facts(self):
        previous = self.client.post("/conversations", json={"main_concern": "My right eye hurts", "language": "English"})
        self.assertEqual(previous.status_code, 201, previous.text)
        parent = previous.json()["visit"]["id"]
        followup = self.client.post("/conversations", json={"main_concern": "It is better today.", "mode": "Voice", "follow_up_of": parent})
        self.assertEqual(followup.status_code, 201, followup.text)
        data = followup.json()
        self.assertEqual(data["visit"]["follow_up_of"], parent)
        self.assertIn("eye", data["next_question"].casefold())
        self.assertEqual(data["messages"][0]["text"], "It is better today.")
        self.assertNotIn("Eye pain", data["visit"]["clinicalFacts"]["reportedSymptoms"])
        response = self.client.post(f"/conversations/{data['visit']['id']}/messages", json={"text": "I cannot breathe"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["progress"]["stopped_for_safety"])
        other = TestClient(app)
        try:
            registered = other.post("/auth/register", json={"full_name": "Other Test", "email": "other@example.test", "password": "TestPass123", "role": "patient"})
            self.assertEqual(registered.status_code, 201)
            forbidden = other.post("/conversations", json={"main_concern": "Better", "follow_up_of": parent})
            self.assertEqual(forbidden.status_code, 404)
        finally:
            other.close()

    def test_coverage_progress_and_question_ids_persist(self):
        started = self.start()
        self.assertEqual(started["progress"]["asked"], 1)
        self.assertEqual(started["progress"]["answered"], 0)
        self.assertEqual(started["progress"]["status"], "collecting")
        self.assertEqual(started["progress"]["coverage"]["explored"], 0)
        self.assertGreater(started["progress"]["coverage"]["relevant"], 0)
        asked, covered, escalated = self.read_state(started["visit"]["id"])
        self.assertEqual(asked, ["cough_onset"])
        self.assertIn("main_concern", covered)
        self.assertFalse(escalated)
        self.assertEqual(
            self.client.get(f"/conversations/{started['visit']['id']}").json()["progress"],
            started["progress"],
        )

    def test_fallback_explores_cough_domains_instead_of_finishing_after_three(self):
        started = self.start()
        visit_id = started["visit"]["id"]
        answers = (
            "It began two days ago.",
            "No breathing difficulty or wheezing.",
            "I have a sore throat and fever, but no chest discomfort.",
        )
        result = None
        for answer in answers:
            result = self.answer(visit_id, answer)
        self.assertIsNotNone(result)
        self.assertEqual(result["progress"]["answered"], 3)
        self.assertEqual(result["progress"]["status"], "collecting")
        self.assertFalse(result["progress"]["coverage"]["completion_ready"])
        self.assertEqual(result["progress"]["coverage"]["domains"]["cough_warning_signs"], "not_covered")
        self.assertIsNotNone(result["next_question"])
        self.assertIsNone(result["draft_report"])
        self.assertFalse(REQUIRED_FACT_IDS)

        for answer in (
            "No blood when coughing or rapidly worsening breathing.",
            "No, I have not had a similar cough before.",
            "No existing conditions, hospital stays, operations, or relevant family history.",
            "No current medicines or supplements, and I took nothing for this cough.",
            "No known allergies.",
            "It is dry and worse at night.",
        ):
            result = self.answer(visit_id, answer)
        self.assertEqual(result["progress"]["status"], "collecting")
        self.assertIn("anything else about your condition", result["next_question"].casefold())
        self.assertIsNone(result["draft_report"])
        result = self.answer(visit_id, "No, that's all.")
        self.assertEqual(result["progress"]["status"], "completed")
        self.assertEqual(result["progress"]["completion_reason"], "clinical_coverage")
        self.assertIsNone(result["next_question"])
        self.assertIsNotNone(result["draft_report"])
        asked, covered, escalated = self.read_state(visit_id)
        self.assertEqual(asked, ["cough_onset", "cough_breathing", "cough_associated", "cough_warning_signs", "cough_previous", "common_medical_history", "common_medications", "common_allergies", "cough_character", "final_open_question"])
        self.assertEqual(len(asked), len(set(asked)))
        self.assertIn("cough_breathing", covered)
        self.assertEqual(self.client.get(f"/conversations/{visit_id}").json()["progress"], result["progress"])
        self.assertFalse(escalated)

    def test_uncertain_answers_remain_distinct_and_do_not_repeat(self):
        started = self.start()
        visit_id = started["visit"]["id"]
        result = None
        for _ in range(3):
            result = self.answer(visit_id, "Not sure")
        self.assertIsNotNone(result)
        self.assertEqual(result["progress"]["answered"], 3)
        self.assertEqual(result["progress"]["status"], "collecting")
        self.assertIsNotNone(result["next_question"])
        self.assertIsNone(result["draft_report"])
        coverage = result["progress"]["coverage"]
        self.assertFalse(coverage["completion_ready"])
        self.assertEqual(coverage["domains"]["cough_onset"], "uncertain")
        self.assertEqual(coverage["clinical_domains"]["cough_onset"], "uncertain")
        self.assertEqual(coverage["domains"]["cough_warning_signs"], "not_covered")
        detail = self.client.get(f"/conversations/{visit_id}").json()
        prompts = [message["text"] for message in detail["messages"] if message["author"] == "CARETAI"]
        self.assertEqual(len(prompts), 4)
        self.assertEqual(len(set(prompts)), len(prompts))
        asked, _, _ = self.read_state(visit_id)
        self.assertEqual(asked, ["cough_onset", "cough_breathing", "cough_associated", "cough_character"])

        additional = self.answer(visit_id, "A dry cough, mostly at night.")
        self.assertEqual(additional["progress"]["answered"], 4)
        self.assertIsNotNone(additional["next_question"])
        self.assertIsNone(additional["draft_report"])
        self.assertEqual(len(self.read_state(visit_id)[0]), 5)

    def test_reliably_prefilled_details_are_skipped_without_broad_inference(self):
        supplied = "Cough for a few days; no known allergies."
        facts = extract_reliable_prefilled_facts(supplied)
        self.assertEqual(facts, {"onset": "for a few days", "allergies": "no known allergies"})
        self.assertEqual(extract_reliable_prefilled_facts("Maybe cough for a few days."), {})

        started = self.start(supplied)
        self.assertEqual(started["next_question"], "Have you noticed shortness of breath, wheezing, or difficulty breathing?")
        self.assertEqual(started["progress"]["asked"], 1)
        asked, covered, _ = self.read_state(started["visit"]["id"])
        self.assertEqual(asked, ["cough_breathing"])
        self.assertTrue({"onset", "allergies", "cough_onset", "common_allergies"}.issubset(set(covered)))

        saved = self.client.get(f"/conversations/{started['visit']['id']}").json()
        detail_by_label = {item["label"]: item["value"] for item in saved["visit"]["notMentioned"]}
        self.assertEqual(detail_by_label["Onset and course"], supplied)
        self.assertEqual(detail_by_label["Known allergies"], supplied)

    def test_question_selection_skips_covered_and_previously_asked_ids(self):
        state = IntakeState()
        first = select_next_question(state)
        self.assertEqual(first["id"], "onset")
        state = state.mark_asked(first["id"]).record_answer((first["fact_id"],))
        second = select_next_question(state)
        self.assertEqual(second["id"], "pattern")
        self.assertNotIn(second["id"], state.asked_question_ids)
        self.assertNotEqual(second["fact_id"], first["fact_id"])

    def test_question_catalog_has_unique_ids_facts_and_prompt_text(self):
        self.assertEqual(len(QUESTIONS), MAX_QUESTIONS)
        self.assertEqual(len({question["id"] for question in QUESTIONS}), MAX_QUESTIONS)
        self.assertEqual(len({question["fact_id"] for question in QUESTIONS}), MAX_QUESTIONS)
        self.assertEqual(len({question["en"] for question in QUESTIONS}), MAX_QUESTIONS)

    def test_fact_mapping_preserves_verbatim_text_and_unknowns_do_not_cover(self):
        visit = {
            "notMentioned": [{"label": QUESTIONS[0]["label"], "value": "Not yet asked"}],
            "quotes": ["Cough"],
            "reportedInformation": [],
            "onset": "Not provided yet",
        }
        raw_reply = "About two days ago; it has not improved."
        fact = extract_fact(QUESTIONS[0], raw_reply)
        updates = apply_fact(visit, fact)
        self.assertEqual(fact.raw_text, raw_reply)
        self.assertEqual(updates["notMentioned"][0]["value"], raw_reply)
        self.assertEqual(updates["onset"], raw_reply)
        self.assertEqual(updates["quotes"][-1], raw_reply)
        unknown = extract_fact(QUESTIONS[4], "I don't know")
        self.assertTrue(unknown.unknown)
        self.assertEqual(unknown.covered_fact_ids, ())
        self.assertTrue(is_unknown_answer("  I DON'T KNOW "))

    def test_correction_cue_is_flagged_without_rewriting_text(self):
        raw_reply = "Actually, I meant the pain began yesterday."
        fact = extract_fact(QUESTIONS[0], raw_reply)
        self.assertTrue(fact.possible_correction)
        self.assertEqual(fact.value, raw_reply)

    def test_safety_check_flags_positive_and_ignores_clear_negation(self):
        urgent = assess_safety("I am having trouble breathing", "English")
        self.assertTrue(urgent.urgent)
        self.assertIn("local emergency number", urgent.response)
        self.assertFalse(assess_safety("I have no chest pain", "English").urgent)
        self.assertFalse(assess_safety("I don't have trouble breathing", "English").urgent)
        self.assertFalse(assess_safety("I have no problem with breathing", "English").urgent)
        self.assertTrue(assess_safety("I am having problem of breathing", "English").urgent)
        self.assertTrue(assess_safety("I am not sure whether I have chest pain").urgent)

    def test_self_harm_safety_preserves_denial_history_uncertainty_and_independent_risk(self):
        denied = assess_safety("No immediate danger or thoughts of harming myself.")
        self.assertFalse(denied.urgent)
        self.assertEqual(denied.classification, "denied")
        self.assertFalse(assess_safety("No, I am not thinking about harming myself.").urgent)

        current = assess_safety("Yes, I have been thinking about hurting myself.")
        self.assertTrue(current.urgent)
        self.assertEqual(current.classification, "current_self_harm_thoughts")

        historical = assess_safety("I used to have those thoughts, but not anymore.")
        self.assertFalse(historical.urgent)
        self.assertEqual(historical.classification, "historical")
        self.assertFalse(assess_safety("I had a suicide attempt years ago.").urgent)

        uncertain = assess_safety("I don't know if I can keep myself safe.")
        self.assertTrue(uncertain.urgent)
        self.assertEqual(uncertain.classification, "uncertain")

        independent_plan = assess_safety(
            "I am not thinking about hurting myself, but I have a plan to end my life."
        )
        self.assertTrue(independent_plan.urgent)
        self.assertEqual(independent_plan.classification, "intent_or_plan")
        recent_attempt = assess_safety("I attempted suicide yesterday.")
        self.assertTrue(recent_attempt.urgent)
        self.assertEqual(recent_attempt.classification, "recent_or_uncertain_attempt")
        independent_warning = assess_safety("No self-harm thoughts, but I cannot breathe.")
        self.assertTrue(independent_warning.urgent)
        self.assertEqual(independent_warning.matched_sign, "breathing difficulty")

    def test_clinical_domain_statuses_are_independent_and_uncertainty_is_not_answered(self):
        state = IntakeState(
            asked_question_ids=("abdominal_location",),
            covered_fact_ids=frozenset({"main_concern", "abdominal_location"}),
            denied_domain_ids=frozenset({"abdominal_location"}),
            main_concern="Abdominal pain",
        )
        domains = state.clinical_coverage["clinical_domains"]
        self.assertEqual(domains["abdominal_location"], "denied")
        self.assertEqual(domains["abdominal_severity"], "not_assessed")
        self.assertEqual(domains["abdominal_character"], "not_assessed")
        self.assertEqual(domains["abdominal_duration"], "not_assessed")

        status_state = IntakeState(
            main_concern="Abdominal pain",
            unknown_domain_ids=frozenset({"abdominal_onset"}),
            uncertain_domain_ids=frozenset({"abdominal_location"}),
        ).clinical_coverage
        self.assertEqual(status_state["domains"]["abdominal_onset"], "unknown")
        self.assertEqual(status_state["clinical_domains"]["abdominal_onset"], "unknown")
        self.assertEqual(status_state["clinical_domains"]["abdominal_location"], "uncertain")

        question = next(item for item in QUESTIONS if item["id"] == "severity")
        uncertain = extract_fact(question, "Maybe about 5 out of 10.")
        self.assertEqual(uncertain.response_status, "uncertain")
        self.assertEqual(uncertain.covered_fact_ids, ())
        self.assertEqual(extract_fact(question, "I am not sure.").response_status, "uncertain")
        self.assertFalse(is_unknown_answer("I am not sure."))
        unanswered = extract_fact(question, "I have no other information.")
        self.assertEqual(unanswered.response_status, "unanswered")

    def test_semantic_duplicates_follow_information_requested_not_topic_labels(self):
        history = [{
            "question_id": "abdominal_location",
            "question": "Where is your abdominal pain?",
            "answer": "On the lower right side.",
        }]
        self.assertTrue(is_semantic_duplicate(
            "Which side of your abdomen hurts?", "abdominal_location", history
        ))
        self.assertFalse(is_semantic_duplicate(
            "How severe is the pain?", "abdominal_severity", history
        ))
        self.assertFalse(is_semantic_duplicate(
            "How severe is the pain, and where is it?", "abdominal_severity", history
        ))
        unclear_history = [{**history[0], "answer": "Not sure"}]
        self.assertFalse(is_semantic_duplicate(
            "Which side of your abdomen hurts?", "abdominal_location", unclear_history,
            reason="Clarify the incomplete location answer",
        ))
        onset_history = [{
            "question_id": "fever_onset",
            "question": "When did your fever first begin?",
            "answer": "Yesterday.",
        }]
        self.assertFalse(is_semantic_duplicate(
            "Has swallowing become painful or difficult since the sore throat began?",
            "fever_neurologic_warning",
            onset_history,
        ))

    def test_abdominal_volunteered_facts_only_cover_their_own_domains(self):
        onset = explicit_coverage_ids("Abdominal pain", "The pain began yesterday.")
        self.assertIn("abdominal_onset", onset)
        self.assertNotIn("abdominal_duration", onset)

        severity_and_character = explicit_coverage_ids(
            "Abdominal pain", "The pain is sharp and about 7 out of 10."
        )
        self.assertIn("abdominal_severity", severity_and_character)
        self.assertIn("abdominal_character", severity_and_character)
        self.assertNotIn("abdominal_location", severity_and_character)
        self.assertNotIn("abdominal_associated", severity_and_character)

        location_only = explicit_coverage_ids("Abdominal pain", "The pain is on my lower right side.")
        self.assertIn("abdominal_location", location_only)
        self.assertNotIn("abdominal_severity", location_only)
        self.assertNotIn("abdominal_associated", location_only)

        episode = explicit_coverage_ids("Abdominal pain", "Each pain episode lasts about 20 minutes.")
        self.assertIn("abdominal_duration", episode)

        uncertain = explicit_coverage_ids("Abdominal pain", "Maybe it is on the right side.")
        self.assertNotIn("abdominal_location", uncertain)

    def test_greeting_is_skipped_and_conversation_summary_keeps_evidence_context(self):
        messages = [
            {"author": "Patient", "text": "hi"},
            {"author": "CARETAI", "text": "When did this concern begin?"},
            {"author": "Patient", "text": "I am having fever for 3 days"},
            {"author": "CARETAI", "text": "How often does it happen? Does anything seem to make it better or worse?"},
            {"author": "Patient", "text": "At nights. Well, it gets worse"},
            {"author": "CARETAI", "text": "How is it affecting daily activities, sleep, or eating?"},
            {"author": "Patient", "text": "sleep"},
            {"author": "CARETAI", "text": "Are there any other symptoms or details you think the doctor should know?"},
            {"author": "Patient", "text": "I am having problem of breathing"},
            {"author": "CARETAI", "text": "What medicines is the patient currently taking, if any?"},
            {"author": "Patient", "text": "nothing"},
            {"author": "CARETAI", "text": "Are there known allergies or sensitivities the doctor should know about?"},
            {"author": "Patient", "text": "Rashes"},
            {"author": "CARETAI", "text": "Since it began, has this concern improved, worsened, or stayed about the same?"},
            {"author": "Patient", "text": "worsened"},
            {"author": "CARETAI", "text": "How severe does this concern feel at its worst?"},
            {"author": "Patient", "text": "Very"},
        ]
        concern = derive_main_concern(messages, "hi")
        self.assertEqual(concern, "I am having fever for 3 days")
        visit = {
            "mainConcern": "hi",
            "language": "English",
            "notMentioned": [
                {"label": "Onset", "value": "I am having fever for 3 days"},
                {"label": "Frequency and pattern", "value": "At nights. Well, it gets worse"},
                {"label": "Daily impact", "value": "sleep"},
                {"label": "Other symptoms or details", "value": "I am having problem of breathing"},
                {"label": "Current medicines", "value": "nothing"},
                {"label": "Known allergies", "value": "Rashes"},
                {"label": "Change over time", "value": "worsened"},
                {"label": "Symptom severity", "value": "Very"},
                {"label": "Relevant health history", "value": "Not yet asked"},
            ],
            "reportedInformation": [
                "I am having fever for 3 days", "At nights. Well, it gets worse",
                "sleep", "I am having problem of breathing", "nothing", "Rashes",
                "worsened", "Very",
            ],
            "review": {"status": "Waiting for doctor review", "patientConfirmed": False},
        }
        draft = build_draft_report(visit, messages)
        self.assertIn("Clinical Summary (synthesized from extracted facts", draft)
        self.assertIn("Main Concern:", draft)
        self.assertIn("History of Present Illness:", draft)
        self.assertIn("Positive Findings:", draft)
        self.assertIn("Fever", draft)
        self.assertIn("Relevant Medical History:", draft)
        self.assertIn("Not yet obtained", draft)
        self.assertIn("breathing difficulty", draft)
        self.assertIn('Patient: I am having fever for 3 days', draft)
        self.assertIn("Patient: hi", draft)
        self.assertIn("Conversation Transcript (chronological; unaltered)", draft)

    def test_clinical_fact_dashboard_extracts_normalizes_and_links_evidence(self):
        visit = {
            "mainConcern": "Headache",
            "language": "English",
            "notMentioned": [
                {"label": "Onset and course", "value": "Not yet asked"},
                {"label": "Headache severity", "value": "Not yet assessed"},
                {"label": "Neurological warning signs", "value": "Not yet asked"},
                {"label": "Current medicines", "value": "I take acetaminophen 200 mg"},
                {"label": "Known allergies", "value": "I'm allergic to penicillin"},
            ],
            "review": {"status": "Waiting for doctor review"},
        }
        messages = [
            {"id": "source-1", "author": "Patient", "text": "I have a sudden headache since yesterday, throbbing and moderate, at my left temple."},
            {"id": "source-2", "author": "Patient", "text": "No nausea or vomiting, and I have neck stiffness and blurry vision."},
        ]
        facts = extract_clinical_facts(visit, messages)
        by_label = {item["label"]: item for item in facts["facts"]}
        self.assertEqual(facts["chiefConcern"], "Headache")
        self.assertEqual(by_label["Main Concern"]["category"], "chief_complaint")
        self.assertEqual(by_label["Onset"]["value"], "Since yesterday")
        self.assertEqual(by_label["Pattern"]["value"], "sudden")
        self.assertEqual(by_label["Location"]["value"], "left temple")
        self.assertEqual(by_label["Character"]["value"], "throbbing")
        self.assertEqual(by_label["Severity"]["value"], "moderate")
        self.assertEqual(by_label["Onset"]["source_message_ids"], ["source-1"])
        self.assertEqual(by_label["Neck stiffness"]["status"], "reported")
        self.assertEqual(by_label["Nausea"]["status"], "denied")
        self.assertEqual(by_label["Visual changes"]["status"], "reported")
        self.assertNotIn("Onset and course", {item["label"] for item in facts["unknownInformation"]})
        self.assertNotIn("Neurological warning signs", {item["label"] for item in facts["unknownInformation"]})
        self.assertEqual(by_label["Current medicines"]["value"], "acetaminophen 200 mg")
        self.assertEqual(by_label["Known allergies"]["value"], "penicillin")
        self.assertIn("Headache", facts["reportedSymptoms"])
        self.assertIn("Neck stiffness", facts["reportedSymptoms"])

    def test_clinical_finding_aliases_are_one_evidence_linked_finding(self):
        messages = [
            {"id": "opening", "author": "Patient", "text": "Fever, neck stiffness, and body aches."},
            {"id": "warning", "author": "Patient", "text": "A stiff neck is also a warning sign."},
        ]
        facts = extract_clinical_facts({"mainConcern": "Fever"}, messages)
        self.assertEqual(facts["reportedSymptoms"], ["Fever", "Neck stiffness", "Body aches"])
        neck = [item for item in facts["facts"] if item["label"].casefold() in {"neck stiffness", "stiff neck"}]
        self.assertEqual(len(neck), 1)
        self.assertEqual(set(neck[0]["source_message_ids"]), {"opening", "warning"})
        summary = format_clinical_summary(facts)
        self.assertEqual(summary.count("- Neck stiffness"), 1)

    def test_medication_information_is_grouped_without_inventing_attributes(self):
        messages = [
            {"id": "question", "author": "CARETAI", "text": "Have you taken any medication for this complaint?"},
            {"id": "answer", "author": "Patient", "text": "I took a Napa Extra."},
        ]
        facts = extract_clinical_facts({"mainConcern": "Fever"}, messages)
        medications = facts["medications"]
        self.assertEqual(len(medications), 1)
        medication = medications[0]
        self.assertEqual(medication["name"], "Napa Extra")
        self.assertEqual(medication["status"], "reported")
        self.assertEqual(medication["use"], "Recent medication use for current complaint")
        self.assertIsNone(medication["amount"])
        self.assertEqual(medication["strength"], "Unknown")
        self.assertEqual(medication["formulation"], "Unknown")
        self.assertEqual(medication["frequency"], "Unknown")
        self.assertEqual(medication["response"], "Unknown")
        self.assertEqual(medication["source_message_ids"], ["answer"])

    def test_distinct_reported_medications_remain_separate(self):
        messages = [
            {"id": "question", "author": "CARETAI", "text": "Have you taken any medication for this complaint?"},
            {"id": "answer", "author": "Patient", "text": "I took Napa Extra and ibuprofen."},
        ]
        facts = extract_clinical_facts({"mainConcern": "Fever"}, messages)
        self.assertEqual([item["name"] for item in facts["medications"]], ["Napa Extra", "Ibuprofen"])

    def test_paired_answers_recover_legacy_unanswered_domains_and_sync_summary(self):
        exchanges = [
            ("abdominal_onset", "When did the pain begin?", "This morning."),
            ("abdominal_location", "Where exactly is the abdominal pain?", "On the right side."),
            ("abdominal_severity", "How severe is your abdominal pain at its worst, from 0 to 10?", "About 7."),
            ("abdominal_character", "How would you describe the pain?", "It feels like twisting."),
            ("abdominal_associated", "Are you experiencing nausea, vomiting, constipation, or diarrhea?", "I feel nauseous, but no vomiting or diarrhea."),
            ("abdominal_previous", "Have you experienced this before?", "No, this is the first time."),
            ("common_medications", "Are you currently taking any medication?", "No."),
            ("common_allergies", "Do you have any known allergies?", "Yes, I have a dust allergy."),
        ]
        messages = [{"id": "opening", "author": "Patient", "text": "I have stomach pain."}]
        details = []
        for index, (question_id, question_text, answer) in enumerate(exchanges, start=1):
            assistant_id = f"assistant-{index}"
            patient_id = f"patient-{index}"
            messages.extend([
                {"id": assistant_id, "author": "CARETAI", "text": question_text},
                {"id": patient_id, "author": "Patient", "text": answer},
            ])
            if question_id == "abdominal_severity":
                # Legacy saved fields can lack a question ID and retain a stale unanswered status.
                details.append({"label": "Pain severity", "value": answer, "status": "unanswered", "source_message_id": patient_id})
            elif question_id == "abdominal_character":
                details.append({"label": "Pain character", "value": answer, "status": "unanswered", "question_id": question_id, "source_message_id": patient_id})
            else:
                extracted = extract_fact(QUESTION_BY_ID[question_id], answer)
                details.append({
                    "label": QUESTION_BY_ID[question_id]["label"],
                    "value": answer,
                    "status": extracted.response_status,
                    "question_id": question_id,
                    "source_message_id": patient_id,
                })
        details.append({"label": "Urinary symptoms", "value": "Not yet asked", "status": "not_asked", "question_id": "abdominal_urinary"})
        original_messages = [dict(message) for message in messages]
        visit = {"mainConcern": "I have stomach pain.", "language": "English", "notMentioned": details}

        severity_answer = extract_fact(QUESTION_BY_ID["abdominal_severity"], "About 7.")
        self.assertEqual(severity_answer.response_status, "reported")
        self.assertIn("abdominal_severity", severity_answer.covered_fact_ids)
        self.assertEqual(extract_fact(QUESTION_BY_ID["abdominal_severity"], "Maybe 8 out of 10.").response_status, "uncertain")
        self.assertEqual(extract_fact(QUESTION_BY_ID["abdominal_severity"], "I don't know").response_status, "unknown")
        self.assertEqual(extract_fact(QUESTION_BY_ID["abdominal_severity"], "I prefer not to answer").response_status, "declined")
        self.assertEqual(extract_fact(QUESTION_BY_ID["abdominal_severity"], "What do you mean?").response_status, "unanswered")
        self.assertEqual(extract_fact(QUESTION_BY_ID["common_medications"], "No.").response_status, "denied")

        facts = extract_clinical_facts(visit, messages)
        by_label = {item["label"]: item for item in facts["facts"]}
        unknown = {item["label"]: item for item in facts["unknownInformation"]}
        self.assertEqual(by_label["Onset and course"]["value"], "This morning")
        self.assertEqual(sum(item.get("question_id") == "abdominal_onset" for item in facts["facts"]), 1)
        self.assertEqual(by_label["Location"]["value"], "right side")
        self.assertEqual(by_label["Severity"]["value"], "7/10")
        self.assertEqual(by_label["Severity"]["question_id"], "abdominal_severity")
        self.assertEqual(by_label["Character"]["value"], "Twisting/cramping sensation")
        self.assertEqual(by_label["Current medicines"]["value"], "None reported")
        self.assertEqual(by_label["Current medicines"]["status"], "denied")
        self.assertEqual(by_label["Known allergies"]["value"], "Dust")
        self.assertEqual(by_label["Nausea"]["status"], "reported")
        self.assertEqual(by_label["Vomiting"]["status"], "denied")
        self.assertEqual(by_label["Diarrhea"]["status"], "denied")
        self.assertEqual(unknown["Constipation"]["status"], "unanswered")
        self.assertEqual(unknown["Urinary symptoms"]["status"], "not_asked")
        self.assertNotIn("Pain severity", unknown)
        self.assertNotIn("Pain character", unknown)
        self.assertIn("Nausea", facts["reportedSymptoms"])
        self.assertIn("Vomiting", facts["deniedSymptoms"])
        self.assertIn("Diarrhea", facts["deniedSymptoms"])
        self.assertNotIn("Nausea", facts["deniedSymptoms"])

        paired = {item["patient_answer"]: item for item in facts["questionAnswerHistory"]}
        self.assertEqual(paired["About 7."]["question_id"], "abdominal_severity")
        self.assertEqual(paired["About 7."]["source_question"], exchanges[2][1])
        self.assertEqual(paired["About 7."]["evidence_reference"]["patient_message_id"], "patient-3")
        summary = format_clinical_summary(facts)
        self.assertIn("Severity: 7/10", summary)
        self.assertIn("Twisting/cramping sensation", summary)
        self.assertIn("Nausea", summary)
        self.assertIn("Constipation: Asked, but not established", summary)
        draft = build_draft_report(visit, messages)
        self.assertIn('Patient: "About 7."', draft)
        self.assertIn('source question: How severe is your abdominal pain', draft)
        self.assertEqual(messages, original_messages)

    def test_fever_prior_episode_count_stays_separate_from_current_pattern(self):
        visit = {
            "mainConcern": "Fever",
            "language": "English",
            "notMentioned": [
                {
                    "label": "Similar episodes", "value": "Not yet assessed", "status": "not_asked",
                    "question_id": "prior_episode", "source_message_id": "patient-prior",
                },
                {
                    "label": "Frequency and pattern", "value": "Not yet assessed", "status": "not_asked",
                    "question_id": "frequency_and_pattern", "source_message_id": "patient-pattern",
                },
            ],
        }
        messages = [
            {"id": "opening", "author": "Patient", "text": "I have a fever."},
            {"id": "ask-prior", "author": "CARETAI", "text": "Have you had a similar fever or episode like this before?"},
            {"id": "patient-prior", "author": "Patient", "text": "Yes, I had this fever two times before."},
            {"id": "ask-pattern", "author": "CARETAI", "text": "Has the fever been constant or coming and going, and is it getting better or worse?"},
            {"id": "patient-pattern", "author": "Patient", "text": "It comes and goes twice daily, and it is worse at night."},
        ]

        facts = extract_clinical_facts(visit, messages)
        additional = {item["label"]: item for item in facts["additionalInformation"]}
        unknown = {item["label"]: item for item in facts["unknownInformation"]}
        self.assertIn("two times before", additional["Previous episodes"]["value"])
        self.assertEqual(additional["Previous episodes"]["status"], "reported")
        self.assertEqual(additional["Pattern and progression"]["value"], "It comes and goes twice daily, and it is worse at night")
        self.assertEqual(additional["Pattern and progression"]["question_id"], "fever_pattern")
        self.assertNotIn("Frequency", additional)
        self.assertNotIn("Similar episodes", unknown)
        self.assertNotIn("Frequency and pattern", unknown)

        prior_only = extract_clinical_facts(
            {
                "mainConcern": "Fever",
                "notMentioned": [
                    {"label": "Similar episodes", "value": "Yes, I had this fever two times before.", "status": "reported", "question_id": "prior_episode", "source_message_id": "patient-prior"},
                    {"label": "Frequency and pattern", "value": "Not yet assessed", "status": "not_asked", "question_id": "frequency_and_pattern"},
                ],
            },
            messages[:3],
        )
        prior_only_unknown = {item["label"]: item for item in prior_only["unknownInformation"]}
        self.assertEqual(prior_only_unknown["Pattern and progression"]["status"], "not_asked")
        self.assertNotIn("Frequency", {item["label"] for item in prior_only["additionalInformation"]})

    def test_source_linked_answers_replace_stale_adaptive_missing_statuses(self):
        exchanges = [
            ("mental_function", "How have these concerns affected sleep, work, study, relationships, or daily activities?", "It has made it hard to sleep and I missed work."),
            ("fever_contacts", "Has anyone around you been unwell recently?", "Several family members have been sick recently."),
            ("abdominal_pattern", "How frequently does the pain occur?", "It comes and goes every hour."),
        ]
        messages = [{"id": "opening", "author": "Patient", "text": "I have stomach pain."}]
        details = []
        for index, (question_id, question_text, answer) in enumerate(exchanges, start=1):
            patient_id = f"patient-{index}"
            messages.extend([
                {"id": f"assistant-{index}", "author": "CARETAI", "text": question_text},
                {"id": patient_id, "author": "Patient", "text": answer},
            ])
            question = QUESTION_BY_ID[question_id]
            details.append({
                "label": question["label"], "value": "Not yet assessed", "status": "not_asked",
                "question_id": question_id, "source_message_id": patient_id,
            })

        facts = extract_clinical_facts(
            {"mainConcern": "Abdominal pain", "notMentioned": details}, messages,
        )
        by_label = {item["label"]: item for item in facts["facts"]}
        unknown = {item["label"]: item for item in facts["unknownInformation"]}
        self.assertEqual(by_label["Daily functioning"]["value"], "It has made it hard to sleep and I missed work")
        self.assertEqual(by_label["Daily functioning"]["status"], "reported")
        self.assertNotIn("Daily functioning", unknown)
        self.assertEqual(by_label["Sick contacts"]["value"], "Several family members have been sick recently")
        self.assertEqual(by_label["Sick contacts"]["status"], "reported")
        self.assertNotIn("Sick contacts", unknown)
        self.assertEqual(by_label["Pain pattern"]["value"], "It comes and goes every hour")
        self.assertEqual(by_label["Pain pattern"]["question_id"], "abdominal_pattern")
        self.assertEqual(sum(item.get("question_id") == "abdominal_pattern" for item in facts["facts"]), 1)
        self.assertNotIn("Pain pattern", unknown)
        self.assertEqual(_infer_question_id("How frequently does the pain occur?", "Abdominal pain"), "abdominal_pattern")
        report = build_draft_report({"mainConcern": "Abdominal pain", "notMentioned": details}, messages)
        self.assertIn("Daily functioning: It has made it hard to sleep and I missed work", report)
        self.assertIn("Sick contacts: Several family members have been sick recently", report)

        unanswered = extract_clinical_facts(
            {
                "mainConcern": "Abdominal pain",
                "notMentioned": [{
                    "label": "Pain pattern", "value": "Asked, but no relevant answer recorded",
                    "status": "unanswered", "question_id": "abdominal_pattern", "source_message_id": "clarification",
                }],
            },
            [
                {"id": "opening", "author": "Patient", "text": "I have stomach pain."},
                {"id": "question", "author": "CARETAI", "text": "How frequently does the pain occur?"},
                {"id": "clarification", "author": "Patient", "text": "What do you mean?"},
            ],
        )
        unanswered_fact = next(item for item in unanswered["unknownInformation"] if item["label"] == "Pain pattern")
        self.assertEqual(unanswered_fact["status"], "unanswered")

    def test_generic_medication_reference_does_not_invent_a_name(self):
        answer = "Yes, I took a medicine for the pain."
        message_id = "medication-answer"
        question = QUESTION_BY_ID["common_medications"]
        extracted = extract_fact(question, answer)
        messages = [
            {"id": "opening", "author": "Patient", "text": "I have stomach pain."},
            {"id": "medication-question", "author": "CARETAI", "text": "Are you currently taking any medication?"},
            {"id": message_id, "author": "Patient", "text": answer},
        ]
        visit = {
            "mainConcern": "Abdominal pain",
            "notMentioned": [{
                "label": question["label"], "value": answer, "question_id": question["id"],
                "status": extracted.response_status, "source_message_id": message_id,
            }],
        }

        facts = extract_clinical_facts(visit, messages)
        additional = {item["label"]: item for item in facts["additionalInformation"]}
        unknown = {item["label"]: item for item in facts["unknownInformation"]}
        self.assertEqual(extracted.response_status, "reported")
        self.assertEqual(additional["Medication use"]["status"], "reported")
        self.assertIn("name not established", additional["Medication use"]["value"].casefold())
        self.assertNotIn("Medication name", additional)
        self.assertEqual(unknown["Medication name"]["status"], "unknown")

    def test_mixed_symptom_uncertainty_and_assessment_status_remain_distinct(self):
        question_text = "Have you experienced headache, breathing difficulty, confusion, or neck stiffness?"
        answer = "I have a headache, but I am not sure about the other symptoms."
        question = QUESTION_BY_ID["abdominal_warning_signs"]
        response = extract_fact(question, answer)
        message_id = "uncertain-answer"
        messages = [
            {"id": "opening", "author": "Patient", "text": "I have stomach pain."},
            {"id": "warning-question", "author": "CARETAI", "text": question_text},
            {"id": message_id, "author": "Patient", "text": answer},
        ]
        visit = {
            "mainConcern": "Abdominal pain",
            "notMentioned": [{
                "label": question["label"], "value": answer, "question_id": question["id"],
                "status": response.response_status, "source_message_id": message_id,
            }],
        }

        facts = extract_clinical_facts(visit, messages)
        by_label = {item["label"]: item for item in facts["facts"]}
        self.assertEqual(response.response_status, "uncertain")
        self.assertEqual(by_label["Headache"]["status"], "reported")
        for symptom in ("Breathing difficulty", "Confusion", "Neck stiffness"):
            self.assertEqual(by_label[symptom]["status"], "uncertain")
            self.assertIn(symptom, facts["uncertainSymptoms"])
            self.assertNotIn(symptom, facts["deniedSymptoms"])

    def test_initial_complaint_aliases_extract_primary_concern(self):
        examples = (
            ("I have a headache.", "Headache"),
            ("I have been coughing for three days.", "Cough"),
            ("My chest hurts.", "Chest pain"),
            ("I feel anxious all the time.", "Anxiety symptoms"),
        )
        for utterance, expected in examples:
            with self.subTest(utterance=utterance):
                self.assertEqual(extract_main_concern(utterance), expected)

        multiple = extract_clinical_facts(
            {"mainConcern": "I have a headache and cough"},
            [{"id": "opening", "author": "Patient", "text": "I have a headache and cough."}],
        )
        self.assertEqual(multiple["chiefConcern"], "Headache")
        self.assertEqual(multiple["reportedSymptoms"], ["Headache", "Cough"])

    def test_stomachache_extracts_main_concern_and_adapts_across_domains(self):
        started = self.start("Hi, I am having stomachache.")
        visit_id = started["visit"]["id"]
        self.assertEqual(started["visit"]["mainConcern"], "Abdominal pain")
        self.assertEqual(started["visit"]["clinicalFacts"]["chiefConcern"], "Abdominal pain")
        self.assertNotEqual(started["visit"]["clinicalFacts"]["chiefConcern"], "Patient-reported concern")
        main_fact = next(item for item in started["visit"]["clinicalFacts"]["facts"] if item["label"] == "Main Concern")
        self.assertEqual(main_fact["source_message_ids"], [started["messages"][0]["id"]])
        self.assertIn("abdomen", started["next_question"].casefold())

        location = self.answer(visit_id, "On the right side.")
        location_fact = next(item for item in location["visit"]["clinicalFacts"]["facts"] if item["label"] == "Location")
        self.assertEqual(location_fact["value"], "right side")
        self.assertIn("begin", location["next_question"].casefold())
        self.assertNotIn("where", location["next_question"].casefold())
        onset = self.answer(visit_id, "It began yesterday; it is 7/10, sharp, and constant.")
        self.assertIn("vomiting", onset["next_question"].casefold())
        associated = self.answer(visit_id, "I have nausea, but no vomiting or diarrhea.")
        self.assertIn("blood", associated["next_question"].casefold())
        self.assertNotIn("where", associated["next_question"].casefold())
        self.assertNotIn("begin", associated["next_question"].casefold())
        self.assertEqual(associated["progress"]["coverage"]["domains"]["abdominal_location"], "covered")
        self.assertEqual(associated["progress"]["coverage"]["domains"]["abdominal_onset"], "covered")
        self.assertEqual(associated["progress"]["coverage"]["domains"]["abdominal_associated"], "covered")

    def test_reported_allergy_reactions_are_linked_and_not_missing(self):
        reaction_answers = ("I get a rash.", "I get rashes.", "My allergy causes skin rashes.")
        for index, reaction_answer in enumerate(reaction_answers, start=1):
            with self.subTest(reaction=reaction_answer):
                messages = [
                    {"id": f"allergy-question-{index}", "author": "CARETAI", "text": "Do you have any known allergies? If so, what happened when exposed?"},
                    {"id": f"allergy-answer-{index}", "author": "Patient", "text": "I have a dust allergy."},
                    {"id": f"reaction-question-{index}", "author": "CARETAI", "text": "What reaction does your allergy cause?"},
                    {"id": f"reaction-answer-{index}", "author": "Patient", "text": reaction_answer},
                ]
                facts = extract_clinical_facts({"mainConcern": "Cough", "language": "English"}, messages)
                by_label = {item["label"]: item for item in facts["facts"]}
                unknown_labels = {item["label"] for item in facts["unknownInformation"]}
                reaction = by_label["Allergy reaction"]

                self.assertEqual(by_label["Known allergies"]["value"], "Dust")
                self.assertEqual(reaction["status"], "reported")
                self.assertEqual(reaction["value"], "Rash" if reaction_answer != "My allergy causes skin rashes." else "Skin rash")
                self.assertEqual(reaction["domain"], "allergy_reaction")
                self.assertEqual(reaction["related_allergy"], "Dust")
                self.assertEqual(reaction["source_message_ids"], [f"reaction-answer-{index}"])
                self.assertFalse(reaction["clarification_required"])
                self.assertNotIn("Allergy reaction", unknown_labels)

    def test_allergy_reaction_remains_unknown_when_no_reaction_was_reported(self):
        messages = [
            {"id": "allergy-question", "author": "CARETAI", "text": "Do you have any known allergies? If so, what happened when exposed?"},
            {"id": "allergy-answer", "author": "Patient", "text": "I have a dust allergy."},
        ]
        facts = extract_clinical_facts({"mainConcern": "Cough", "language": "English"}, messages)
        unknown = {item["label"]: item for item in facts["unknownInformation"]}

        self.assertEqual(unknown["Allergy reaction"]["status"], "unknown")
        self.assertTrue(unknown["Allergy reaction"]["clarification_required"])
        self.assertEqual(unknown["Allergy reaction"]["related_allergy"], "Dust")
        self.assertNotIn("Allergy reaction", {item["label"] for item in facts["additionalInformation"]})

    def test_fever_facts_remain_paired_and_consistent_across_reports(self):
        visit = {
            "mainConcern": "Fever",
            "language": "English",
            "notMentioned": [
                {"label": "Measured temperature and severity", "value": "Not yet assessed", "status": "not_asked", "question_id": "fever_temperature", "source_message_id": "m3"},
                {"label": "Current medicines", "value": "Not yet assessed", "status": "not_asked", "question_id": "common_medications", "source_message_id": "m8"},
                {"label": "Known allergies", "value": "Not yet assessed", "status": "not_asked", "question_id": "common_allergies", "source_message_id": "m9"},
                {"label": "Previous episodes", "value": "Not yet assessed", "status": "not_asked", "question_id": "fever_previous", "source_message_id": "m6"},
            ],
        }
        messages = [
            {"id": "m0", "author": "Patient", "text": "Hey"},
            {"id": "a0", "author": "CARETAI", "text": "What brings you in today?"},
            {"id": "m1", "author": "Patient", "text": "My fever"},
            {"id": "a1", "author": "CARETAI", "text": "When did it start?"},
            {"id": "m2", "author": "Patient", "text": "It's started yesterday."},
            {"id": "a2", "author": "CARETAI", "text": "Have you measured a temperature? If so, what was the reading, when, and in which unit?"},
            {"id": "m3", "author": "Patient", "text": "It is 102degree currently."},
            {"id": "a3", "author": "CARETAI", "text": "What other symptoms, if any, have occurred along with the fever?"},
            {"id": "m4", "author": "Patient", "text": "I have sore throat"},
            {"id": "a4", "author": "CARETAI", "text": "With the fever, have you noticed a stiff neck, confusion, unusual difficulty staying awake, or a new breathing problem?"},
            {"id": "m5", "author": "Patient", "text": "not any of them"},
            {"id": "a5", "author": "CARETAI", "text": "Have you had a similar fever or episode like this before?"},
            {"id": "m6", "author": "Patient", "text": "It's the first time"},
            {"id": "a6", "author": "CARETAI", "text": "Do you have any ongoing health conditions, major hospital stays or operations, or relevant family health history the doctor should know about?"},
            {"id": "m7", "author": "Patient", "text": "no, i am usually a healthy person"},
            {"id": "a7", "author": "CARETAI", "text": "Are you taking any medicines or supplements now, or have you used anything for this problem? If so, what was the name and dose, and when was it last taken?"},
            {"id": "m8", "author": "Patient", "text": "Well, I took a Napa extra 5ml"},
            {"id": "a8", "author": "CARETAI", "text": "Do you have any known medication or other allergies? If so, what happened when you were exposed?"},
            {"id": "m9", "author": "Patient", "text": "Well, I just have dust allergy."},
        ]
        original_messages = [dict(message) for message in messages]

        facts = extract_clinical_facts(visit, messages)
        by_label = {item["label"]: item for item in facts["facts"]}
        unknown_labels = {item["label"] for item in facts["unknownInformation"]}

        self.assertEqual(by_label["Main Concern"]["value"], "Fever")
        self.assertEqual(by_label["Onset"]["value"], "Yesterday")
        self.assertEqual(by_label["Measured temperature"]["value"], "102 degrees")
        self.assertEqual(by_label["Measured temperature"]["status"], "reported")
        self.assertNotRegex(by_label["Measured temperature"]["value"], r"°\s*[CF]|\b(?:Celsius|Fahrenheit)\b")
        self.assertIn("Temperature unit", unknown_labels)
        self.assertIn("Sore throat", facts["reportedSymptoms"])
        self.assertEqual(set(facts["deniedSymptoms"]), {"Neck stiffness", "Confusion", "Unusual drowsiness", "Breathing difficulty"})
        self.assertNotIn("Fever", facts["deniedSymptoms"])
        self.assertEqual(by_label["Previous episodes"]["value"], "No previous similar episodes reported")
        self.assertEqual(by_label["Relevant medical history"]["value"], "No known medical conditions reported")
        self.assertEqual(by_label["Relevant medical history"]["status"], "reported")
        self.assertEqual(by_label["Medication name"]["value"], "Napa Extra")
        self.assertEqual(by_label["Reported medication amount"]["value"], "5 ml")
        self.assertIn("Medication strength/concentration", unknown_labels)
        self.assertIn("Regular current medications", unknown_labels)
        self.assertEqual(by_label["Known allergies"]["value"], "Dust")
        self.assertIn("Allergy reaction", unknown_labels)
        self.assertIn("Allergy severity", unknown_labels)
        self.assertNotIn("Current medicines", unknown_labels)
        self.assertNotIn("Known allergies", unknown_labels)
        self.assertNotIn("Previous episodes", unknown_labels)

        paired = {item["patient_answer"]: item for item in facts["questionAnswerHistory"]}
        temp_pair = paired["It is 102degree currently."]
        self.assertEqual(temp_pair["question_id"], "fever_temperature")
        self.assertIn("which unit", temp_pair["source_question"])
        self.assertEqual(temp_pair["evidence_reference"]["patient_message_id"], "m3")
        warning_pair = paired["not any of them"]
        self.assertEqual(warning_pair["question_id"], "fever_neurologic_warning")
        self.assertEqual(messages, original_messages)

        summary = format_clinical_summary(facts)
        doctor_summary = summary.split("Summary for Doctor Review:", 1)[1]
        for value in ("102 degrees (unit not confirmed)", "Sore throat", "No previous similar episodes reported", "No known medical conditions reported", "Napa Extra; reported amount 5 ml", "Dust", "Allergy reaction: Not established"):
            with self.subTest(value=value):
                self.assertIn(value, doctor_summary)
        self.assertIn("unknowns are not negative findings", doctor_summary.casefold())
        self.assertIn("not a diagnosis", doctor_summary.lower())

        draft = build_draft_report(visit, messages)
        for exact_answer in ("My fever", "It's started yesterday.", "It is 102degree currently.", "not any of them", "Well, I took a Napa extra 5ml", "Well, I just have dust allergy."):
            with self.subTest(answer=exact_answer):
                self.assertIn(f'Patient: "{exact_answer}"', draft)
        self.assertIn("Paired Question-and-Answer Evidence", draft)
        self.assertIn("source question: Have you measured a temperature", draft)

    def test_complete_summary_has_all_sections_and_separates_uncertainty(self):
        facts = extract_clinical_facts(
            {"mainConcern": "Abdominal pain", "language": "English", "notMentioned": [{"label": "Allergies", "value": "Not yet asked"}]},
            [
                {"id": "opening", "author": "Patient", "text": "Hi, I am having stomachache."},
                {"id": "detail", "author": "Patient", "text": "Maybe nausea; no vomiting."},
            ],
        )
        summary = format_clinical_summary(facts)
        required_sections = (
            "Main Concern:", "History of Present Illness:", "Positive Findings:",
            "Relevant Negative Findings:", "Relevant Medical History:",
            "Current Medications:", "Known Allergies:", "Additional Information:",
            "Information Not Yet Known:", "Potential Safety Concerns:",
            "Summary for Doctor Review:",
        )
        for heading in required_sections:
            with self.subTest(heading=heading):
                self.assertIn(heading, summary)
        self.assertIn("Abdominal pain", summary)
        self.assertIn("Uncertain report (clarify): Nausea", summary)
        self.assertIn("Allergies: Not yet assessed", summary)
        allergy_status = next(item for item in facts["unknownInformation"] if item["label"] == "Allergies")
        self.assertEqual(allergy_status["status"], "not_asked")
        self.assertNotIn("Missing Information:", summary)

    def test_draft_keeps_unknowns_and_verbatim_transcript(self):
        visit = {
            "mainConcern": "Cough",
            "language": "English",
            "notMentioned": [
                {"label": "Onset", "value": "Patient/caregiver said they do not know"},
                {"label": "Known allergies", "value": "Not yet asked"},
            ],
            "review": {"status": "Waiting for doctor review"},
        }
        messages = [
            {"author": "Patient", "text": "Cough"},
            {"author": "CARETAI", "text": "When did it begin?"},
            {"author": "Patient", "text": "I don't know"},
        ]
        draft = build_draft_report(visit, messages)
        self.assertIn("Onset: Patient does not know", draft)
        self.assertIn("Known allergies: Not yet assessed", draft)
        self.assertIn("Patient: I don't know", draft)
        self.assertIn("not a diagnosis", draft)

    def test_urgent_start_escalates_without_asking_routine_questions(self):
        started = self.start("I am having trouble breathing")
        self.assertIsNone(started["next_question"])
        self.assertEqual(started["progress"]["status"], "escalated")
        self.assertEqual(started["progress"]["completion_reason"], "safety_escalation")
        self.assertEqual(started["progress"]["asked"], 0)
        self.assertTrue(started["progress"]["stopped_for_safety"])
        self.assertIn("Urgent safety note", started["messages"][-1]["text"])
        self.assertNotIn("When did this concern begin", started["messages"][-1]["text"])
        self.assertIsNotNone(started["draft_report"])
        asked, _, escalated = self.read_state(started["visit"]["id"])
        self.assertEqual(asked, [])
        self.assertTrue(escalated)


if __name__ == "__main__":
    unittest.main()

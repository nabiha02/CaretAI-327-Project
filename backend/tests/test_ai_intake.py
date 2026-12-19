"""Fictional-patient integration checks for AI-guided CARETAI turns."""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline.intake_state import IntakeState
from app.pipeline.orchestration import _select_turn_question
from app.pipeline.clinical_question_bank import matching_complaints
from app.pipeline.safety_checks import assess_safety


class AIIntakeIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "ai-intake.sqlite3"
        self.previous = {
            key: os.environ.get(key)
            for key in ("CARETAI_DB_PATH", "CARETAI_AI_ENABLED", "CRAFTX_API_KEY")
        }
        os.environ["CARETAI_DB_PATH"] = str(self.database_path)
        os.environ["CARETAI_AI_ENABLED"] = "false"
        os.environ["CRAFTX_API_KEY"] = "test-only-key"
        self.client = TestClient(app)
        registered = self.client.post(
            "/auth/register",
            json={"full_name": "Test Patient", "email": "ai-intake@example.test", "password": "TestPass123", "role": "patient"},
        )
        if registered.status_code != 201:
            self.client.close()
            raise AssertionError(registered.text)

    def tearDown(self):
        self.client.close()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temp_dir.cleanup()

    def asked_ids(self, visit_id):
        connection = sqlite3.connect(self.database_path)
        try:
            row = connection.execute('SELECT "askedQuestionIds" FROM visits WHERE id = ?', (str(visit_id),)).fetchone()
        finally:
            connection.close()
        self.assertIsNotNone(row)
        return json.loads(row[0])

    def answer_for_question(self, question_id, concern=""):
        answers = {
            "throat_swallowing": "I can swallow water and saliva, but it is painful.",
            "throat_onset": "It began yesterday.",
            "throat_associated": "No fever, cough, or other symptoms.",
            "throat_previous": "No, I have never had a similar throat problem before.",
            "throat_severity": "It is moderate, about 4 out of 10.",
            "onset": "It began yesterday.",
            "other_details": "No other symptoms or details.",
            "prior_episode": "No, I have not had this same concern before.",
            "health_history": "No existing conditions, hospital stays, operations, or relevant family history.",
            "medications": "No current medicines or supplements, and I took no medicine for this problem.",
            "allergies": "No known allergies.",
            "fever_onset": "It began yesterday.",
            "fever_temperature": "I measured 38 C yesterday.",
            "fever_associated": "I have mild headache and chills.",
            "fever_neurologic_warning": "No neck stiffness, confusion, unusual drowsiness, or new breathing problem.",
            "fever_neurologic_clarification": "No confusion, stiff neck, unusual difficulty staying awake, or breathing problems.",
            "fever_previous": "No, I have not had a similar fever before.",
            "fever_pattern": "It comes and goes and is improving.",
            "fever_hydration": "I can drink fluids and urinate as usual.",
            "fever_impact": "The fever has not affected my usual activities, sleep, work, or eating.",
            "fever_treatment": "I took paracetamol 500 mg last night and it helped a little.",
            "fever_exposure": "No recent travel or unusual exposure.",
            "fever_contacts": "No sick contacts; no one around me has been unwell recently.",
            "headache_onset": "It began gradually yesterday.",
            "headache_character": "It is throbbing at both temples.",
            "headache_associated": "I have mild nausea and light sensitivity.",
            "headache_warning_signs": "No weakness, numbness, confusion, fainting, or neck stiffness.",
            "headache_previous": "No, I have not had a similar headache before.",
            "headache_severity": "It is moderate, about 5 out of 10.",
            "headache_visual": "No blurred vision or other vision changes.",
            "headache_triggers": "Nothing clearly triggers it; resting helps.",
            "abdominal_onset": "It began yesterday.",
            "abdominal_location": "The pain is strongest in my lower right abdomen.",
            "abdominal_associated": "Mild nausea, but no vomiting, diarrhea, or constipation.",
            "abdominal_warning_signs": "No blood in vomit or stool, fainting, or rapidly worsening pain.",
            "abdominal_previous": "No, I have not had this kind of abdominal pain before.",
            "abdominal_character": "It is a moderate cramping pain that comes and goes.",
            "abdominal_urinary": "No pain or changes when urinating.",
            "abdominal_radiation": "The pain does not spread anywhere else.",
            "abdominal_eating": "Eating does not seem to change the pain.",
            "cough_onset": "It began two days ago.",
            "cough_breathing": "No shortness of breath, wheezing, or difficulty breathing.",
            "cough_associated": "I have a sore throat and fever, but no chest discomfort.",
            "cough_warning_signs": "No blood when coughing or rapidly worsening breathing.",
            "cough_previous": "No, I have not had a similar cough before.",
            "cough_character": "It is a dry cough, worse at night.",
            "cough_impact": "It affects my sleep a little.",
            "cough_exposure": "No recent illness or relevant exposure.",
            "chest_onset": "It began this morning.",
            "chest_character": "A tight feeling that comes and goes.",
            "chest_associated": "No breathlessness, sweating, nausea, dizziness, or spreading pain.",
            "chest_warning_signs": "No breathlessness, sweating, nausea, dizziness, or spreading pain.",
            "chest_previous": "No, I have not had similar discomfort before.",
            "chest_severity": "It is moderate, about 4 out of 10.",
            "mental_feelings": "I feel anxious and overwhelmed.",
            "mental_safety": "No immediate danger or thoughts of harming myself or anyone else.",
            "mental_function": "Sleep and work have been affected.",
            "mental_previous_care": "No, I have not discussed this with anyone before.",
            "mental_onset": "It began a few weeks ago.",
            "mental_support": "A close friend feels supportive.",
            "common_medical_history": "No existing conditions, hospital stays, operations, or relevant family history.",
            "common_medications": "No current medicines or supplements, and I took no medicine for this problem.",
            "common_allergies": "No known allergies.",
            "eye_onset": "It began yesterday and is unchanged.",
            "eye_laterality": "Right eye.",
            "eye_vision": "No blurred, double, or reduced vision.",
            "eye_injury": "No injury, chemical exposure, or contact lens use.",
            "eye_severity": "Moderate, about 4 out of 10.",
            "eye_previous": "No, this is the first time.",
            "eye_appearance": "No redness, swelling, discharge, watering, itching, or light sensitivity.",
            "eye_character": "It is a mild burning ache.",
            "eye_associated": "No headache or other symptoms.",
        }
        if question_id == "fever_temperature" and "39" in concern:
            return "39 C measured last night."
        if question_id == "final_open_question":
            return "No, that's all."
        return answers.get(question_id, "I do not have any other relevant information about that.")

    def finish_local_interview(self, visit_id, turn, overrides=None):
        overrides = overrides or {}
        for _ in range(40):
            if turn["progress"]["status"] != "collecting":
                break
            question_id = self.asked_ids(visit_id)[-1]
            answer = overrides.get(question_id, self.answer_for_question(question_id, turn["visit"]["mainConcern"]))
            response = self.client.post(f"/conversations/{visit_id}/messages", json={"text": answer})
            self.assertEqual(response.status_code, 200, response.text)
            turn = response.json()
        self.assertNotEqual(turn["progress"]["status"], "collecting", "interview did not reach a clinical disposition")
        return turn

    async def test_throat_followups_use_complaint_and_answers_without_provider(self):
        started = self.client.post("/conversations", json={"main_concern": "Hello"}).json()
        visit_id = started["visit"]["id"]
        first = self.client.post(
            f"/conversations/{visit_id}/messages",
            json={"text": "My throat hurts and I have a fever since yesterday."},
        ).json()
        self.assertEqual(first["visit"]["mainConcern"], "Sore throat")
        self.assertIn("swallow", first["next_question"].casefold())
        second = self.client.post(
            f"/conversations/{visit_id}/messages",
            json={"text": "I can swallow liquids and saliva, but it is painful."},
        ).json()
        self.assertNotIn("swallow", second["next_question"].casefold())
        self.assertNotIn("begin", second["next_question"].casefold())
        self.assertIn("throat", second["next_question"].casefold())
        self.assertEqual(second["progress"]["coverage"]["domains"]["throat_onset"], "covered")
        self.assertEqual(second["progress"]["coverage"]["domains"]["throat_swallowing"], "covered")

    async def test_complete_throat_intake_keeps_required_coverage(self):
        started = self.client.post("/conversations", json={"main_concern": "I have a sore throat."}).json()
        final = self.finish_local_interview(started["visit"]["id"], started)
        self.assertTrue(final["progress"]["coverage"]["completion_ready"])
        self.assertFalse(final["progress"]["stopped_for_safety"])
        self.assertIsNotNone(final["draft_report"])

    async def test_throat_opening_prefilled_facts_and_bangla_fallback(self):
        started = self.client.post("/conversations", json={
            "main_concern": "Sore throat since yesterday. I can swallow water and saliva."
        }).json()
        self.assertNotIn("swallow", started["next_question"].casefold())
        self.assertNotIn("begin", started["next_question"].casefold())
        self.assertEqual(started["progress"]["coverage"]["domains"]["throat_swallowing"], "covered")
        bangla = self.client.post("/conversations", json={
            "main_concern": "আমার গলা ব্যথা", "language": "বাংলা"
        }).json()
        self.assertIn("গিলতে", bangla["next_question"])

    async def test_throat_unrelated_swallowing_answer_stays_unanswered(self):
        started = self.client.post("/conversations", json={"main_concern": "My throat hurts."}).json()
        turn = self.client.post(
            f"/conversations/{started['visit']['id']}/messages", json={"text": "I have a headache."}
        ).json()
        self.assertNotEqual(turn["progress"]["coverage"]["domains"]["throat_swallowing"], "covered")
        field = next(item for item in turn["visit"]["notMentioned"] if item.get("question_id") == "throat_swallowing")
        self.assertEqual(field["status"], "unanswered")

    async def test_throat_ai_uses_prior_answer_and_bank_when_provider_fails(self):
        os.environ["CARETAI_AI_ENABLED"] = "true"
        replies = [
            {"action": "ask_question", "domain_id": "throat_swallowing", "question": "How is swallowing affected by your sore throat?", "reason": "Check swallowing."},
            {"action": "ask_question", "domain_id": "throat_severity", "question": "How severe is the throat pain when you swallow?", "reason": "Clarify severity after painful swallowing."},
        ]
        captured = []

        async def provider(messages, **kwargs):
            captured.append(messages)
            return json.dumps(replies.pop(0))

        with patch("app.services.ai_service._post_completion", new=AsyncMock(side_effect=provider)):
            started = self.client.post("/conversations", json={"main_concern": "Throat pain since yesterday."}).json()
            turn = self.client.post(
                f"/conversations/{started['visit']['id']}/messages",
                json={"text": "I can swallow liquids and saliva, but it hurts."},
            ).json()
        self.assertEqual(turn["next_question"], "How severe is the throat pain when you swallow?")
        history = json.loads(captured[1][-1]["content"])["previous_questions_and_patient_answers"]
        self.assertEqual(history[-1]["answer"], "I can swallow liquids and saliva, but it hurts.")

        with patch("app.services.ai_intake.generate_next_interview_turn", new=AsyncMock(return_value=None)):
            fallback = self.client.post("/conversations", json={"main_concern": "My throat hurts."}).json()
        self.assertIn("swallow", fallback["next_question"].casefold())

    async def test_throat_safety_stops_on_urgent_reports(self):
        for urgent in (
            "I cannot swallow my saliva", "No fever and I can't swallow my saliva",
            "I can't swallow anything", "My throat is swelling", "I have difficulty breathing",
        ):
            with self.subTest(urgent=urgent):
                started = self.client.post("/conversations", json={"main_concern": "My throat hurts."}).json()
                turn = self.client.post(
                    f"/conversations/{started['visit']['id']}/messages", json={"text": urgent}
                ).json()
                self.assertTrue(turn["progress"]["stopped_for_safety"])
                self.assertIsNone(turn["next_question"])
                self.assertIn("urgent", turn["assistant_message"]["text"].casefold())
        self.assertFalse(assess_safety("I can swallow my saliva and have no difficulty breathing").urgent)

    async def test_complaints_can_start_with_different_tailored_questions(self):
        examples = [
            (
                "I have had a fever since yesterday.",
                {"topic": "fever_temperature", "question": "Have you checked a measured temperature, and when?"},
            ),
            (
                "My head has been aching today.",
                {"topic": "headache_severity", "question": "How intense is the headache at its worst, from 0 to 10?"},
            ),
            (
                "I have abdominal pain.",
                {"topic": "abdominal_location", "question": "Where in your abdomen does the pain feel strongest?"},
            ),
        ]
        for concern, suggestion in examples:
            with self.subTest(concern=concern), patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value=suggestion),
            ):
                response = self.client.post("/conversations", json={"main_concern": concern})
                self.assertEqual(response.status_code, 201, response.text)
                data = response.json()
                self.assertEqual(data["next_question"], suggestion["question"])
                self.assertEqual(data["progress"]["asked"], 1)
                self.assertIsNone(data["draft_report"])

    async def test_clinical_coverage_completion_keeps_report_and_patient_confirmation(self):
        with (
            patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value={"topic": "headache_onset", "question": "When did the headache begin?"}),
            ),
            patch(
                "app.api.conversations.suggest_followup_question",
                new=AsyncMock(return_value={"action": "complete_interview", "completion": True}),
            ),
        ):
            started = self.client.post("/conversations", json={"main_concern": "A fictional headache"}).json()
            visit_id = started["visit"]["id"]
            first = self.client.post(f"/conversations/{visit_id}/messages", json={"text": "Since yesterday."}).json()
            self.assertEqual(first["progress"]["status"], "collecting")
            final = self.finish_local_interview(visit_id, first)

        self.assertIsNone(final["next_question"])
        self.assertEqual(final["progress"]["status"], "completed")
        self.assertEqual(final["progress"]["completion_reason"], "clinical_coverage")
        self.assertTrue(final["progress"]["coverage"]["completion_ready"])
        self.assertIsNotNone(final["draft_report"])
        draft = final["draft_report"]["summary"]
        self.assertIn("Clinical Summary (synthesized from extracted facts", draft)
        self.assertIn("Information Not Yet Known:", draft)
        self.assertIn("Current Medications:", draft)
        self.assertIn("Conversation Transcript (chronological; unaltered)", draft)
        self.assertIn("Patient: It is throbbing at both temples.", draft)
        self.assertIn("Nausea", draft)

        confirmation = self.client.post(
            f"/visits/{visit_id}/confirm",
            json={"reviewed_fields": {"Main concern": "Headache, patient-confirmed"}},
        )
        self.assertEqual(confirmation.status_code, 200, confirmation.text)
        self.assertEqual(confirmation.json()["visit"]["status"], "Confirmed")
        self.assertTrue(confirmation.json()["visit"]["review"]["patientConfirmed"])
        self.assertEqual(
            confirmation.json()["visit"]["review"]["patientCorrections"]["Main concern"],
            "Headache, patient-confirmed",
        )

    async def test_abdominal_answers_are_synchronized_through_patient_confirmation(self):
        started = self.client.post("/conversations", json={"main_concern": "I have stomach pain."})
        self.assertEqual(started.status_code, 201, started.text)
        visit_id = started.json()["visit"]["id"]
        final = self.finish_local_interview(visit_id, started.json(), overrides={
            "abdominal_onset": "This morning.",
            "abdominal_location": "On the right side.",
            "abdominal_severity": "About 7.",
            "abdominal_character": "It feels like twisting.",
            "abdominal_associated": "I feel nauseous, but no vomiting or diarrhea.",
            "abdominal_previous": "No, this is the first time.",
            "common_medications": "No.",
            "common_allergies": "Yes, I have a dust allergy.",
        })
        self.assertEqual(final["progress"]["status"], "completed")
        self.assertIn("final_open_question", self.asked_ids(visit_id))
        conversation = self.client.get(f"/conversations/{visit_id}").json()
        assistant_questions = [message["text"].casefold() for message in conversation["messages"] if message["author"] == "CARETAI"]
        self.assertTrue(any("anything else" in question for question in assistant_questions))

        confirmation = self.client.post(
            f"/visits/{visit_id}/confirm",
            json={"reviewed_fields": {"Main concern": "Abdominal pain"}},
        )
        self.assertEqual(confirmation.status_code, 200, confirmation.text)
        confirmed = confirmation.json()
        self.assertTrue(confirmed["visit"]["review"]["patientConfirmed"])
        confirmed_facts = confirmed["visit"]["clinicalFacts"]
        by_label = {item["label"]: item for item in confirmed_facts["facts"]}
        unknown = {item["label"]: item for item in confirmed_facts["unknownInformation"]}
        self.assertEqual(by_label["Severity"]["value"], "7/10")
        self.assertEqual(by_label["Character"]["value"], "Twisting/cramping sensation")
        self.assertEqual(by_label["Current medicines"]["value"], "None reported")
        self.assertEqual(by_label["Known allergies"]["value"], "Dust")
        self.assertIn("Nausea", confirmed_facts["reportedSymptoms"])
        self.assertIn("Vomiting", confirmed_facts["deniedSymptoms"])
        self.assertIn("Diarrhea", confirmed_facts["deniedSymptoms"])
        self.assertEqual(unknown["Constipation"]["status"], "unanswered")
        self.assertIn('Patient: "About 7."', confirmed["report"]["summary"])
        self.assertIn("Severity: 7/10", confirmed["report"]["summary"])
        self.assertIn("Nausea", confirmed["report"]["summary"])

    async def test_greeting_is_not_the_main_concern_and_fever_gets_adaptive_followup(self):
        started = self.client.post("/conversations", json={"main_concern": "hi"})
        self.assertEqual(started.status_code, 201, started.text)
        opening = started.json()
        visit_id = opening["visit"]["id"]
        self.assertEqual(opening["visit"]["mainConcern"], "Not yet reported")
        self.assertEqual(opening["next_question"], "What would you like the doctor to help with today?")
        self.assertEqual(opening["progress"]["asked"], 1)

        reply = self.client.post(
            f"/conversations/{visit_id}/messages",
            json={"text": "I am having fever for 3 days"},
        )
        self.assertEqual(reply.status_code, 200, reply.text)
        data = reply.json()
        self.assertEqual(data["visit"]["mainConcern"], "Fever")
        self.assertEqual(data["next_question"], "Have you measured a temperature? If so, what was the reading, when, and in which unit?")
        self.assertEqual(data["assistant_message"]["text"], data["next_question"])
        details = {item["label"]: item["value"] for item in data["visit"]["notMentioned"]}
        self.assertEqual(details["Onset"], "for 3 days")
        saved_draft = self.client.post(f"/conversations/{visit_id}/draft-report")
        self.assertEqual(saved_draft.status_code, 201, saved_draft.text)
        report = saved_draft.json()["report"]["summary"]
        self.assertIn("Main Concern:\nFever", report)
        self.assertIn("Patient: hi", report)
        self.assertFalse(saved_draft.json()["visit"]["review"].get("patientConfirmed", False))

        confirmed = self.client.post(
            f"/visits/{visit_id}/confirm",
            json={"reviewed_fields": {"Main concern": "I am having fever for 3 days"}},
        )
        self.assertEqual(confirmed.status_code, 409, confirmed.text)
        self.assertFalse(self.client.get(f"/conversations/{visit_id}").json()["visit"]["review"].get("patientConfirmed", False))

    async def test_semantic_location_repeat_is_rejected_and_fallback_moves_to_onset(self):
        state = IntakeState(
            answered=1,
            asked_question_ids=("abdominal_location",),
            covered_fact_ids=frozenset({"main_concern", "abdominal_location"}),
            main_concern="Abdominal pain",
        )
        conversation = [
            {"author": "CARETAI", "text": "Where exactly is your stomach pain?"},
            {"author": "Patient", "text": "On the right side."},
        ]
        question, text = _select_turn_question(
            state,
            "English",
            {"topic": "abdominal_onset", "question": "Which part of your stomach hurts?"},
            "Abdominal pain",
            conversation=conversation,
        )
        self.assertEqual(question["id"], "abdominal_onset")
        self.assertIn("begin", text.casefold())
        self.assertNotIn("where", text.casefold())

    async def test_valid_ai_question_is_primary_over_catalog_order(self):
        state = IntakeState(covered_fact_ids=frozenset({"main_concern"}))
        suggestion = {
            "question_id": "severity",
            "question": "What was the highest temperature measured, and when?",
        }
        with patch(
            "app.pipeline.orchestration.select_next_question",
            side_effect=AssertionError("catalog should only be used as a fallback"),
        ):
            question, text = _select_turn_question(state, "English", suggestion)
        self.assertEqual(question["id"], "severity")
        self.assertEqual(text, suggestion["question"])

    async def test_report_ai_runs_only_on_completion_not_later_updates(self):
        with (
            patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value={"topic": "headache_onset", "question": "When did it begin?"}),
            ),
            patch(
                "app.api.conversations.suggest_followup_question",
                new=AsyncMock(return_value={"action": "complete_interview", "completion": True}),
            ),
            patch(
                "app.api.conversations.refresh_report_with_ai",
                new=AsyncMock(return_value=None),
            ) as report_refresh,
        ):
            started = self.client.post(
                "/conversations", json={"main_concern": "Fictional headache"}
            ).json()
            visit_id = started["visit"]["id"]
            first = self.client.post(
                f"/conversations/{visit_id}/messages", json={"text": "Since yesterday."}
            ).json()
            report_refresh.assert_not_awaited()
            final = self.finish_local_interview(visit_id, first)
            self.assertEqual(final["progress"]["status"], "completed")
            report_refresh.assert_awaited_once()
            self.assertEqual(str(report_refresh.await_args.args[0]), visit_id)

            later_update = self.client.post(
                f"/conversations/{visit_id}/messages", json={"text": "No new symptoms."}
            )
            self.assertEqual(later_update.status_code, 200, later_update.text)
            report_refresh.assert_awaited_once()
            self.assertEqual(str(report_refresh.await_args.args[0]), visit_id)

    async def test_ai_report_is_synthesized_and_keeps_unknowns_and_transcript(self):
        os.environ["CARETAI_AI_ENABLED"] = "true"
        synthesized = (
            "Chief Complaint\nFever with headache.\n"
            "History of Present Illness\nFever began yesterday; maximum reported temperature is 39 °C.\n"
            "Positive Findings\nFever and headache.\n"
            "Negative Findings\nCough and vomiting denied.\n"
            "Information Requiring Further Assessment\nThe patient does not know their current medicines.\n"
            "Clinical Documentation Note\nPatient-reported information; the cause has not been established."
        )
        captured_fields = {}

        async def organize(messages, intake_fields=None):
            patient_messages = [
                item for item in messages if item.get("author") in {"Patient", "Caregiver"}
            ]
            captured_fields["fields"] = intake_fields
            ids = [item["id"] for item in patient_messages]
            return {
                "summary": {"text": synthesized, "message_ids": ids},
                "sections": {
                    "Positive Findings": ids,
                    "Negative Findings": ids,
                },
            }

        with (
            patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value={"topic": "fever_onset", "question": "When did the fever begin?"}),
            ),
            patch(
                "app.api.conversations.suggest_followup_question",
                new=AsyncMock(return_value={"action": "complete_interview", "completion": True}),
            ),
            patch("app.services.ai_intake.organize_report_evidence", new=AsyncMock(side_effect=organize)),
        ):
            started = self.client.post(
                "/conversations", json={"main_concern": "A fictional fever"}
            ).json()
            visit_id = started["visit"]["id"]
            first = self.client.post(
                f"/conversations/{visit_id}/messages", json={"text": "It began yesterday."}
            ).json()
            response = self.finish_local_interview(
                visit_id,
                first,
                overrides={
                    "fever_temperature": "39 C; I have a headache and no cough.",
                    "common_medications": "I don't know which medicines I take.",
                },
            )

        report = response["draft_report"]["summary"]
        self.assertIn("Clinical Summary (synthesized from extracted facts", report)
        self.assertIn("Main Concern:", report)
        self.assertIn("Fever", report)
        self.assertIn("Headache", report)
        self.assertIn("Cough", report)
        self.assertIn("Information Not Yet Known:", report)
        self.assertIn("Current medicines: Patient does not know", report)
        self.assertIn("AI-organized Evidence Excerpts", report)
        self.assertIn("Conversation Transcript (chronological; unaltered)", report)
        self.assertIn("Patient: 39 C; I have a headache and no cough.", report)
        medication_field = next(field for field in captured_fields["fields"] if field["question_id"] == "common_medications")
        self.assertEqual(medication_field["status"], "unknown")
        self.assertNotIn("diagnosis:", report.casefold())

    async def test_complaint_scenarios_display_the_ai_generated_question(self):
        scenarios = [
            ("Fever and headache since yesterday", "fever_temperature", "Have you measured a temperature, and when?"),
            ("Fever for two days, no other symptoms", "fever_temperature", "Have you measured a temperature? If so, what was the reading, when, and in which unit?"),
            ("Headache with nausea since yesterday", "headache_character", "Where is the headache, and how would you describe it?"),
            ("Abdominal pain with vomiting since yesterday", "abdominal_location", "Where is the pain strongest in your abdomen?"),
        ]
        for concern, topic, question in scenarios:
            with self.subTest(concern=concern), patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value={"action": "ask_question", "topic": topic, "question": question}),
            ):
                response = self.client.post("/conversations", json={"main_concern": concern})
                self.assertEqual(response.status_code, 201, response.text)
                data = response.json()
                self.assertEqual(data["next_question"], question)
                self.assertEqual(data["messages"][-1]["text"], question)
                self.assertEqual(data["progress"]["asked"], 1)
                self.assertNotEqual(data["next_question"], "What would you like the doctor to help with today?")

    async def test_provider_generated_question_is_adaptive_and_returned_unchanged(self):
        os.environ["CARETAI_AI_ENABLED"] = "true"
        replies = [
            {
                "action": "ask_question",
                "domain_id": "fever_onset",
                "question": "When did your fever first begin?",
                "reason": "The timeline is not yet clear.",
            },
            {
                "action": "ask_question",
                "domain_id": "fever_neurologic_warning",
                "question": "Has swallowing become painful or difficult since the sore throat began?",
                "reason": "Follow up on the reported sore throat with a distinct symptom check.",
            },
        ]
        captured_prompts = []

        async def provider(messages, **kwargs):
            captured_prompts.append(messages)
            return json.dumps(replies.pop(0))

        with patch(
            "app.services.ai_service._post_completion",
            new=AsyncMock(side_effect=provider),
        ), self.assertLogs("app.pipeline.orchestration", level="INFO") as diagnostics:
            started = self.client.post(
                "/conversations", json={"main_concern": "I have a fever."}
            )
            self.assertEqual(started.status_code, 201, started.text)
            initial = started.json()
            self.assertEqual(initial["next_question"], "When did your fever first begin?")
            self.assertEqual(initial["messages"][-1]["text"], initial["next_question"])

            visit_id = initial["visit"]["id"]
            answer = "It began yesterday; my temperature was 102 F and I have a sore throat."
            followup = self.client.post(
                f"/conversations/{visit_id}/messages", json={"text": answer}
            )
            self.assertEqual(followup.status_code, 200, followup.text)
            turn = followup.json()

        expected = "Has swallowing become painful or difficult since the sore throat began?"
        self.assertEqual(turn["next_question"], expected)
        self.assertEqual(turn["assistant_message"]["text"], expected)
        self.assertEqual(turn["progress"]["asked"], 2)
        paired_history = json.loads(captured_prompts[1][-1]["content"])[
            "previous_questions_and_patient_answers"
        ]
        self.assertEqual(paired_history[-1]["question"], "When did your fever first begin?")
        self.assertEqual(paired_history[-1]["answer"], answer)
        self.assertIn("clinical_domain=fever_onset", diagnostics.output[0])
        self.assertIn("ai_response_accepted=true", diagnostics.output[0])
        self.assertTrue(any(
            "previous_question_ref=fever_onset" in line
            and "duplicate_detection=passed" in line
            and "ai_response_accepted=true" in line
            for line in diagnostics.output
        ))
        self.assertEqual(replies, [])

    async def test_truncated_provider_turn_uses_controlled_fallback_with_reason(self):
        os.environ["CARETAI_AI_ENABLED"] = "true"
        from app.services.ai_service import AIServiceError

        with patch(
            "app.services.ai_service._post_completion",
            new=AsyncMock(side_effect=AIServiceError("CraftX response was truncated at the output-token limit.")),
        ), self.assertLogs("app.pipeline.orchestration", level="INFO") as diagnostics:
            response = self.client.post(
                "/conversations", json={"main_concern": "I have a fever."}
            )
        self.assertEqual(response.status_code, 201, response.text)
        result = response.json()
        self.assertIsNotNone(result["next_question"])
        self.assertIn("fallback_reason=provider_output_truncated", "\n".join(diagnostics.output))
        self.assertEqual(result["progress"]["asked"], 1)

    async def test_real_local_api_workflow_runs_all_12_fictional_scenarios_without_provider(self):
        from app.services.ai_service import is_ai_enabled

        self.assertFalse(is_ai_enabled(), "scenario run must not use billable CraftX requests")
        scenarios = [
            ("stomachache", "I have a stomachache since yesterday.", {}, "abdominal_pain"),
            ("headache", "I have a headache since this morning.", {}, "headache"),
            ("fever", "I have had a fever since yesterday.", {}, "fever"),
            ("chest discomfort", "I have had chest discomfort since this morning.", {}, "chest_discomfort"),
            ("cough", "I have had a cough for two days.", {}, "cough"),
            ("multiple symptoms", "I have a stomachache since yesterday with nausea and diarrhea.", {}, "abdominal_pain"),
            ("existing condition", "I have a cough and a history of asthma.", {"common_medical_history": "I have asthma and was hospitalized once for it; no operations."}, "cough"),
            ("current medications", "I have a cough. I take metformin 500 mg every morning and took paracetamol 500 mg last night.", {}, "cough"),
            ("known allergy", "I have a cough and a penicillin allergy that caused a rash.", {}, "cough"),
            ("previous episode", "I have a cough again.", {"cough_previous": "Yes, I had a similar cough before, about two months ago."}, "cough"),
            ("unknown medical history", "I have a headache today.", {"common_medical_history": "I don't know my medical history."}, "headache"),
            ("declines information", "I have a fever since yesterday.", {"common_allergies": "I prefer not to provide allergy information."}, "fever"),
        ]
        required_sections = (
            "Main Concern:", "History of Present Illness:", "Positive Findings:",
            "Relevant Negative Findings:", "Relevant Medical History:", "Current Medications:",
            "Known Allergies:", "Additional Information:", "Information Not Yet Known:",
            "Potential Safety Concerns:", "Summary for Doctor Review:",
        )
        completed = {}
        for label, concern, overrides, complaint_id in scenarios:
            with self.subTest(scenario=label):
                started = self.client.post("/conversations", json={"main_concern": concern})
                self.assertEqual(started.status_code, 201, started.text)
                visit_id = started.json()["visit"]["id"]
                turn = started.json()
                asked_ids = []
                prompts = []
                for _ in range(40):
                    if turn["progress"]["status"] != "collecting":
                        break
                    question_id = self.asked_ids(visit_id)[-1]
                    self.assertNotIn(question_id, asked_ids)
                    asked_ids.append(question_id)
                    prompts.append(turn["next_question"])
                    answer = overrides.get(question_id, self.answer_for_question(question_id, turn["visit"]["mainConcern"]))
                    reply = self.client.post(f"/conversations/{visit_id}/messages", json={"text": answer})
                    self.assertEqual(reply.status_code, 200, reply.text)
                    turn = reply.json()
                self.assertEqual(turn["progress"]["status"], "completed")
                self.assertTrue(turn["progress"]["coverage"]["completion_ready"])
                self.assertIn(complaint_id, matching_complaints(turn["visit"]["mainConcern"]))
                self.assertEqual(len(prompts), len(set(prompts)), "patient-facing questions repeated")
                for required_id in ("common_medical_history", "common_medications", "common_allergies"):
                    self.assertIn(turn["progress"]["coverage"]["domains"][required_id], {"covered", "unknown", "declined"})
                report = turn["draft_report"]["summary"]
                for heading in required_sections:
                    self.assertIn(heading, report)
                completed[label] = {"turn": turn, "asked": asked_ids, "report": report}

        multiple_facts = completed["multiple symptoms"]["turn"]["visit"]["clinicalFacts"]["reportedSymptoms"]
        self.assertIn("Abdominal pain", multiple_facts)
        self.assertIn("Nausea", multiple_facts)
        self.assertIn("Diarrhea", multiple_facts)
        history = completed["existing condition"]["report"]
        self.assertIn("asthma", history.casefold())
        medication_visit = completed["current medications"]["turn"]["visit"]
        self.assertTrue(any("metformin 500 mg" in item["value"].casefold() for item in medication_visit["clinicalFacts"]["additionalInformation"]))
        allergy_visit = completed["known allergy"]["turn"]["visit"]
        self.assertTrue(any("penicillin" in item["value"].casefold() for item in allergy_visit["clinicalFacts"]["additionalInformation"]))
        previous_visit = completed["previous episode"]["turn"]["visit"]
        self.assertEqual(previous_visit["notMentioned"][next(i for i, item in enumerate(previous_visit["notMentioned"]) if item.get("question_id") == "cough_previous")]["status"], "reported")
        unknown_visit = completed["unknown medical history"]["turn"]["visit"]
        history_fact = next(item for item in unknown_visit["clinicalFacts"]["unknownInformation"] if item["label"] == "Relevant medical history")
        self.assertEqual(history_fact["status"], "unknown")
        declined_visit = completed["declines information"]["turn"]["visit"]
        allergy_fact = next(item for item in declined_visit["clinicalFacts"]["unknownInformation"] if item["label"] == "Known allergies")
        self.assertEqual(allergy_fact["status"], "declined")

    async def test_simulated_patients_require_complaint_specific_core_coverage(self):
        scenarios = [
            ("Fever since yesterday", "fever_temperature", ("fever_onset", "fever_temperature", "fever_associated", "fever_neurologic_warning", "fever_previous", "fever_pattern", "fever_hydration", "fever_impact", "fever_exposure", "fever_contacts"), {"common_medications": "I take paracetamol 500 mg at night for this problem."}),
            ("Headache since yesterday with nausea", "headache_character", ("headache_onset", "headache_character", "headache_associated", "headache_warning_signs", "headache_previous"), {}),
            ("Abdominal pain", "abdominal_location", ("abdominal_onset", "abdominal_location", "abdominal_associated", "abdominal_warning_signs", "abdominal_previous"), {}),
            ("Cough", "cough_onset", ("cough_onset", "cough_breathing", "cough_associated", "cough_warning_signs", "cough_previous"), {}),
            ("Chest discomfort", "chest_onset", ("chest_onset", "chest_character", "chest_associated", "chest_warning_signs", "chest_previous"), {}),
            ("Anxiety", "mental_feelings", ("mental_feelings", "mental_safety", "mental_function", "mental_previous_care"), {}),
        ]

        for concern, initial_topic, core_domains, overrides in scenarios:
            with self.subTest(concern=concern), patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value={
                    "action": "ask_question",
                    "topic": initial_topic,
                    "question": f"Simulated initial question about {initial_topic.replace('_', ' ')}?",
                }),
            ), patch(
                "app.api.conversations.suggest_followup_question",
                new=AsyncMock(return_value={"action": "complete_interview", "completion": True}),
            ):
                started = self.client.post("/conversations", json={"main_concern": concern})
                self.assertEqual(started.status_code, 201, started.text)
                visit_id = started.json()["visit"]["id"]
                self.assertIsNotNone(started.json()["next_question"])
                self.assertIsNone(started.json()["draft_report"])
                result = self.finish_local_interview(visit_id, started.json(), overrides)

                self.assertEqual(result["progress"]["status"], "completed")
                self.assertEqual(result["progress"]["completion_reason"], "clinical_coverage")
                self.assertTrue(result["progress"]["coverage"]["completion_ready"])
                domains = result["progress"]["coverage"]["domains"]
                for domain in core_domains:
                    self.assertIn(domains[domain], {"covered", "unknown", "declined"}, domain)
                for domain in ("common_medical_history", "common_medications", "common_allergies"):
                    self.assertIn(domains[domain], {"covered", "declined"}, domain)
                transcript = self.client.get(f"/conversations/{visit_id}").json()["messages"]
                prompts = [m["text"] for m in transcript if m["author"] == "CARETAI" and "?" in m["text"]]
                self.assertEqual(len(prompts), len(set(prompts)), "questions should not repeat")
                self.assertGreater(len(prompts), len(core_domains))
                if concern.startswith("Fever"):
                    self.assertTrue(any("paracetamol" in text.casefold() for text in result["visit"]["reportedInformation"]))

    async def test_interview_reselects_after_answer_and_uses_bank_when_model_unavailable(self):
        with (
            patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value={"topic": "headache_onset", "question": "When did the headache begin?"}),
            ),
            patch(
                "app.api.conversations.suggest_followup_question",
                new=AsyncMock(return_value={
                    "action": "ask_question",
                    "topic": "headache_severity",
                    "question": "At its worst, how much does the headache affect your usual activities?",
                }),
            ),
        ):
            started = self.client.post("/conversations", json={"main_concern": "Headache"}).json()
            visit_id = started["visit"]["id"]
            reply = self.client.post(
                f"/conversations/{visit_id}/messages",
                json={"text": "Since yesterday, with nausea."},
            )
        self.assertEqual(reply.status_code, 200, reply.text)
        turn = reply.json()
        self.assertEqual(turn["next_question"], "At its worst, how much does the headache affect your usual activities?")
        self.assertEqual(turn["assistant_message"]["text"], turn["next_question"])
        self.assertEqual(turn["progress"]["asked"], 2)

        fallback = self.client.post(
            "/conversations", json={"main_concern": "Abdominal pain with vomiting since yesterday"}
        ).json()
        self.assertEqual(fallback["progress"]["asked"], 1)
        self.assertIn("abdomen", fallback["next_question"].lower())

    async def test_fever_partial_safety_answer_triggers_adaptive_clarification_and_carries_missing_domains(self):
        with patch(
            "app.api.conversations.suggest_initial_question",
            new=AsyncMock(return_value={
                "action": "ask_question",
                "topic": "fever_neurologic_warning",
                "question": "With the fever, have you had confusion, a stiff neck, unusual difficulty staying awake, or a new breathing problem?",
            }),
        ):
            started = self.client.post("/conversations", json={"main_concern": "I have a fever."}).json()
            visit_id = started["visit"]["id"]
            partial = self.client.post(
                f"/conversations/{visit_id}/messages", json={"text": "Yes, I have a headache."}
            ).json()

        self.assertEqual(partial["progress"]["coverage"]["domains"]["fever_neurologic_warning"], "unanswered")
        warning_detail = next(item for item in partial["visit"]["notMentioned"] if item.get("question_id") == "fever_neurologic_warning")
        self.assertEqual(warning_detail["status"], "unanswered")
        exposure_detail = next(item for item in partial["visit"]["notMentioned"] if item.get("question_id") == "fever_exposure")
        self.assertEqual(exposure_detail["status"], "not_asked")
        warning_unknown = next(item for item in partial["visit"]["clinicalFacts"]["unknownInformation"] if item["label"] == "Warning signs")
        self.assertEqual(warning_unknown["status"], "unanswered")
        self.assertIn("clear answer", partial["next_question"].casefold())
        self.assertIn("confusion", partial["next_question"].casefold())
        self.assertEqual(self.asked_ids(visit_id)[-1], "fever_neurologic_clarification")
        question_history = self.client.get(f"/conversations/{visit_id}").json()["messages"]
        assistant_questions = [item["text"] for item in question_history if item["author"] == "CARETAI" and "?" in item["text"]]
        self.assertEqual(len(assistant_questions), len(set(assistant_questions)))

        clarified_answer = "No confusion, stiff neck, unusual difficulty staying awake, or breathing problems."
        clarified = self.client.post(
            f"/conversations/{visit_id}/messages", json={"text": clarified_answer}
        ).json()
        self.assertNotEqual(clarified["progress"]["coverage"]["domains"]["fever_neurologic_warning"], "unanswered")
        clarified_card = next(item for item in clarified["visit"]["notMentioned"] if item["label"] == "Warning signs")
        self.assertEqual(clarified_card["value"], clarified_answer)
        self.assertEqual(clarified_card["status"], "denied")
        final = self.finish_local_interview(
            visit_id,
            clarified,
            {
                "fever_previous": "Yes, I had this fever two times before.",
                "fever_pattern": "It comes and goes twice daily, and it is worse at night.",
                "fever_hydration": "I can drink fluids and urinate as usual.",
                "fever_impact": "The fever has affected my work and sleep.",
                "fever_exposure": "I have not travelled recently and know of no relevant exposure.",
                "fever_contacts": "No sick contacts; no one around me has been unwell.",
            },
        )
        self.assertEqual(final["progress"]["status"], "completed")
        asked = self.asked_ids(visit_id)
        for question_id in (
            "fever_neurologic_clarification", "fever_previous", "fever_pattern",
            "fever_hydration", "fever_impact", "fever_exposure", "fever_contacts",
        ):
            self.assertIn(question_id, asked)
        self.assertEqual(asked.count("fever_neurologic_warning"), 1)

        facts = final["visit"]["clinicalFacts"]
        additional = {item["label"]: item for item in facts["additionalInformation"]}
        self.assertIn("two times before", additional["Previous episodes"]["value"])
        self.assertEqual(additional["Pattern and progression"]["value"], "It comes and goes twice daily, and it is worse at night")
        self.assertEqual(additional["Daily impact"]["value"], "The fever has affected my work and sleep")
        self.assertEqual(additional["Travel and exposure"]["value"], "I have not travelled recently and know of no relevant exposure")
        self.assertEqual(additional["Sick contacts"]["value"], "No sick contacts; no one around me has been unwell")
        self.assertNotIn("Frequency", additional)
        report = final["draft_report"]["summary"]
        for value in (
            "Previous episodes: Yes, I had this fever two times before",
            "Pattern and progression: It comes and goes twice daily, and it is worse at night",
            "Daily impact: The fever has affected my work and sleep",
            "Travel and exposure: I have not travelled recently and know of no relevant exposure",
            "Sick contacts: No sick contacts; no one around me has been unwell",
        ):
            self.assertIn(value, report)
        self.assertIn("Information Not Yet Known:", report)

    async def test_unknown_answer_is_preserved_as_unknown_not_negative(self):
        followups = [
            {"topic": "fever_neurologic_warning", "question": "Any neck stiffness, confusion, or unusual drowsiness?"},
            {"topic": "fever_hydration", "question": "Can you drink fluids and urinate as usual?"},
            {"action": "complete_interview", "completion": True},
        ]
        with (
            patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value={"topic": "fever_temperature", "question": "Have you measured a temperature?"}),
            ),
            patch("app.api.conversations.suggest_followup_question", new=AsyncMock(side_effect=followups)),
        ):
            started = self.client.post("/conversations", json={"main_concern": "Fever"}).json()
            visit_id = started["visit"]["id"]
            self.client.post(f"/conversations/{visit_id}/messages", json={"text": "I don't know"})
            self.client.post(
                f"/conversations/{visit_id}/messages",
                json={"text": "No neck stiffness, confusion, or unusual drowsiness."},
            )
            final = self.client.post(f"/conversations/{visit_id}/messages", json={"text": "Not sure"}).json()

        facts = final["visit"]["clinicalFacts"]
        self.assertIn("Measured temperature and severity", [item["label"] for item in facts["unknownInformation"]])
        self.assertIn("Neck stiffness", facts["deniedSymptoms"])
        self.assertIn("Confusion", facts["deniedSymptoms"])
        self.assertNotIn("Fever", facts["deniedSymptoms"])
        conversation = self.client.get(f"/conversations/{visit_id}").json()
        self.assertIn("I don't know", [item["text"] for item in conversation["messages"]])

    async def test_patient_correction_confirmation_and_edit_preserve_original_evidence(self):
        followups = [
            {"topic": "fever_neurologic_warning", "question": "Any neck stiffness, confusion, or unusual drowsiness?"},
            {"topic": "fever_associated", "question": "What other symptoms have occurred with the fever?"},
            *([{"action": "complete_interview", "completion": True}] * 40),
        ]
        with (
            patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value={"topic": "fever_temperature", "question": "Have you measured a temperature?"}),
            ),
            patch("app.api.conversations.suggest_followup_question", new=AsyncMock(side_effect=followups)),
        ):
            started = self.client.post(
                "/conversations", json={"main_concern": "Fever with headache since yesterday"}
            ).json()
            visit_id = started["visit"]["id"]
            self.client.post(f"/conversations/{visit_id}/messages", json={"text": "39 C"})
            self.client.post(
                f"/conversations/{visit_id}/messages",
                json={"text": "No neck stiffness, confusion, unusual drowsiness, or breathing problems."},
            )
            final = self.client.post(
                f"/conversations/{visit_id}/messages",
                json={"text": "It comes and goes and is improving. No other symptoms. Actually, the maximum was 38 C, not 39 C."},
            ).json()
            for _ in range(30):
                if self.asked_ids(visit_id)[-1] == "final_open_question":
                    break
                final = self.client.post(
                    f"/conversations/{visit_id}/messages", json={"text": "I don't know."}
                ).json()
            self.assertIn("anything else about your condition", final["next_question"].casefold())
            final = self.client.post(
                f"/conversations/{visit_id}/messages", json={"text": "No, that's all."}
            ).json()

        temperatures = [item["value"] for item in final["visit"]["clinicalFacts"]["additionalInformation"] if "temperature" in item["label"].lower()]
        self.assertEqual(temperatures, ["38 °C"])
        confirmed = self.client.post(
            f"/visits/{visit_id}/confirm",
            json={"reviewed_fields": {"Main concern": "Fever with headache", "Timeline": "38 °C"}},
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertTrue(confirmed.json()["visit"]["review"]["patientConfirmed"])
        self.assertEqual(confirmed.json()["visit"]["review"]["patientCorrections"]["Timeline"], "38 °C")
        saved = self.client.get(f"/conversations/{visit_id}").json()
        patient_text = [item["text"] for item in saved["messages"] if item["author"] == "Patient"]
        self.assertIn("39 C", patient_text)
        self.assertTrue(any("Actually, the maximum was 38 C, not 39 C." in text for text in patient_text))
        self.assertIn("38 °C", confirmed.json()["report"]["summary"])

    async def test_eye_pain_final_open_question_facts_and_confirmation(self):
        turn = self.client.post(
            "/conversations", json={"main_concern": "I am having eye pain."}
        ).json()
        visit_id = turn["visit"]["id"]
        self.assertEqual(turn["visit"]["mainConcern"], "Eye pain")
        self.assertIn("eye", turn["next_question"].casefold())

        for _ in range(30):
            if self.asked_ids(visit_id)[-1] == "final_open_question":
                break
            question_id = self.asked_ids(visit_id)[-1]
            answer = self.answer_for_question(question_id, turn["visit"]["mainConcern"])
            response = self.client.post(f"/conversations/{visit_id}/messages", json={"text": answer})
            self.assertEqual(response.status_code, 200, response.text)
            turn = response.json()
        self.assertEqual(self.asked_ids(visit_id)[-1], "final_open_question")
        self.assertFalse(turn["progress"]["completed"])
        self.assertIn("anything else about your condition", turn["next_question"].casefold())
        blocked = self.client.post(f"/visits/{visit_id}/confirm", json={"reviewed_fields": {}})
        self.assertEqual(blocked.status_code, 409)

        turn = self.client.post(
            f"/conversations/{visit_id}/messages", json={"text": "My right eye is watering too."}
        ).json()
        self.assertIn("Watering eyes", turn["visit"]["clinicalFacts"]["reportedSymptoms"])
        for _ in range(5):
            if turn["progress"]["completed"]:
                break
            question_id = self.asked_ids(visit_id)[-1]
            turn = self.client.post(
                f"/conversations/{visit_id}/messages",
                json={"text": self.answer_for_question(question_id, turn["visit"]["mainConcern"])},
            ).json()
        self.assertTrue(turn["progress"]["completed"])
        detail = self.client.get(f"/conversations/{visit_id}").json()
        final_question = "Thank you for your patience. Is there anything else about your condition or symptoms that you would like to tell us?"
        self.assertEqual(sum(message["text"] == final_question for message in detail["messages"]), 1)
        self.assertIn("Previous Episodes:", turn["visit"]["summary"])
        final_row = next(row for row in turn["visit"]["clinicalFacts"]["questionAnswerHistory"] if row["question_id"] == "final_open_question")
        self.assertEqual(final_row["patient_answer"], "My right eye is watering too.")
        self.assertTrue(final_row["evidence_reference"]["patient_message_id"])

        confirmed = self.client.post(
            f"/visits/{visit_id}/confirm",
            json={"reviewed_fields": {"Main concern": "Right eye pain"}},
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertEqual(confirmed.json()["visit"]["mainConcern"], "Eye pain")
        transcript = self.client.get(f"/conversations/{visit_id}").json()["messages"]
        self.assertTrue(any(message["text"] == "I am having eye pain." for message in transcript))
        self.assertTrue(any(message["text"] == "My right eye is watering too." for message in transcript))

    async def test_mental_health_denial_does_not_escalate_but_plan_still_does(self):
        safety_question = {
            "topic": "mental_safety",
            "question": "Are you in immediate danger or thinking about harm right now?",
        }
        for answer, expected_status in (
            ("No immediate danger or thoughts of harming myself.", "collecting"),
            ("I am not thinking about hurting myself, but I have a plan to end my life.", "escalated"),
        ):
            with self.subTest(answer=answer), patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value=safety_question),
            ):
                started = self.client.post("/conversations", json={"main_concern": "Anxiety"}).json()
                visit_id = started["visit"]["id"]
                reply = self.client.post(
                    f"/conversations/{visit_id}/messages", json={"text": answer}
                ).json()
                self.assertEqual(reply["progress"]["status"], expected_status)
                if expected_status == "collecting":
                    self.assertEqual(
                        reply["progress"]["coverage"]["clinical_domains"]["mental_safety"],
                        "denied",
                    )
                    self.assertEqual(reply["visit"]["clinicalFacts"]["safetyAssessments"][-1]["status"], "denied")
                else:
                    self.assertEqual(reply["progress"]["completion_reason"], "safety_escalation")

    async def test_emergency_start_does_not_call_the_model(self):
        os.environ["CARETAI_AI_ENABLED"] = "true"
        with (
            patch(
                "app.services.ai_intake.generate_next_interview_turn",
                new=AsyncMock(),
            ) as model_call,
            patch(
                "app.services.ai_intake.organize_report_evidence",
                new=AsyncMock(),
            ) as report_call,
        ):
            response = self.client.post(
                "/conversations",
                json={"main_concern": "Cough with breathing difficulty."},
            )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertTrue(response.json()["progress"]["stopped_for_safety"])
        self.assertIsNone(response.json()["next_question"])
        self.assertIn("Urgent safety note", response.json()["messages"][-1]["text"])
        model_call.assert_not_awaited()
        report_call.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()

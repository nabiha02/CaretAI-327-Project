"""End-to-end API checks for saving a patient conversation and doctor draft."""

import os
import sqlite3
import tempfile
import unittest
from uuid import UUID
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app


class ConversationFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "test.sqlite3"
        self.previous_database_path = os.environ.get("CARETAI_DB_PATH")
        self.previous_ai_enabled = os.environ.get("CARETAI_AI_ENABLED")
        os.environ["CARETAI_DB_PATH"] = str(self.database_path)
        os.environ["CARETAI_AI_ENABLED"] = "false"
        self.client = TestClient(app)
        registered = self.client.post(
            "/auth/register",
            json={"full_name": "Test Patient", "email": "conversation@example.test", "password": "TestPass123", "role": "patient"},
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

    def start_conversation(self, **overrides):
        payload = {"main_concern": "Cough", "reporter": "Caregiver"}
        payload.update(overrides)
        response = self.client.post("/conversations", json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_conversation_saves_transcript_and_draft_with_unknowns(self):
        started = self.start_conversation()
        visit_id = started["visit"]["id"]
        self.assertEqual(str(UUID(visit_id)), visit_id)
        for message in started["messages"]:
            self.assertEqual(str(UUID(message["id"])), message["id"])
            self.assertEqual(message["visit_id"], visit_id)
        self.assertEqual(started["progress"]["answered"], 0)
        self.assertEqual(started["progress"]["asked"], 1)
        self.assertEqual(started["progress"]["status"], "collecting")
        self.assertIn("domains", started["progress"]["coverage"])
        self.assertEqual(started["messages"][0]["author"], "Caregiver")

        answers = [
            "About two days ago; it has not improved.",
            "No breathing difficulty or wheezing.",
            "Actually, I should add that the throat is sore.",
            "No blood when coughing or rapidly worsening breathing.",
            "No, I have not had a similar cough before.",
            "No existing conditions, hospital stays, operations, or relevant family history.",
            "No current medicines or supplements, and I took nothing for this cough.",
            "No known allergies.",
            "It is a dry cough with some mucus, mostly at night.",
        ]
        final = None
        for answer in answers:
            response = self.client.post(
                f"/conversations/{visit_id}/messages", json={"text": answer}
            )
            self.assertEqual(response.status_code, 200, response.text)
            final = response.json()

        self.assertEqual(final["progress"]["answered"], 9)
        self.assertEqual(final["progress"]["status"], "collecting")
        self.assertIn("anything else about your condition", final["next_question"].casefold())
        self.assertIsNone(final["draft_report"])
        final = self.client.post(
            f"/conversations/{visit_id}/messages", json={"text": "No, that's all."}
        ).json()
        self.assertEqual(final["progress"]["status"], "completed")
        self.assertEqual(final["progress"]["completion_reason"], "clinical_coverage")
        report = final["draft_report"]
        self.assertEqual(str(UUID(report["id"])), report["id"])
        self.assertEqual(report["visit_id"], visit_id)
        self.assertEqual(report["status"], "Draft")
        stored = sqlite3.connect(self.database_path)
        visit_id_type = next(row[2] for row in stored.execute("PRAGMA table_info(visits)") if row[1] == "id")
        self.assertEqual(visit_id_type, "TEXT")
        self.assertEqual(stored.execute("SELECT id FROM visits").fetchone()[0], visit_id)
        self.assertEqual(stored.execute("SELECT visit_id FROM messages WHERE id = ?", (started["messages"][0]["id"],)).fetchone()[0], visit_id)
        self.assertEqual(stored.execute("SELECT visit_id FROM reports WHERE id = ?", (report["id"],)).fetchone()[0], visit_id)
        stored.close()
        self.assertIn("not a diagnosis", report["summary"])
        self.assertIn("Not yet assessed", report["summary"])
        self.assertIn("Patient corrections or additions", report["summary"])
        self.assertIn("Actually, I should add", report["summary"])
        self.assertIn("CARETAI:", report["summary"])

        saved = self.client.get(f"/conversations/{visit_id}")
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(len(saved.json()["messages"]), 22)
        listed = self.client.get(f"/reports/?visit_id={visit_id}&status=Draft")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 1)
        self.assertEqual(listed.json()[0]["id"], report["id"])

    def test_incomplete_report_keeps_unasked_details_visible(self):
        started = self.start_conversation()
        visit_id = started["visit"]["id"]
        response = self.client.post(f"/conversations/{visit_id}/draft-report")
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()["report"]["summary"]
        self.assertIn("Onset and course not yet established.", draft)
        self.assertIn("Information Not Yet Obtained (unknown is not negative)", draft)
        self.assertIn("Doctor review:", draft)

        # The draft is persisted to disk, not held only in the request process.
        reopened_client = TestClient(app)
        reopened_client.cookies.update(self.client.cookies)
        reloaded = reopened_client.get(f"/reports/?visit_id={visit_id}")
        reopened_client.close()
        self.assertEqual(reloaded.status_code, 200)
        self.assertEqual(reloaded.json()[0]["summary"], draft)

    def test_existing_visit_message_and_report_routes_use_the_same_store(self):
        visit_response = self.client.post(
            "/visits/",
            json={
                "date": "2026-10-26",
                "mode": "Chat",
                "language": "English",
                "status": "Confirmed",
                "mainConcern": "Headache",
                "onset": "Yesterday",
                "reportedInformation": ["Headache since yesterday"],
                "quotes": ["My head hurts"],
                "summary": "Patient-reported headache.",
                "notMentioned": [],
                "review": {"status": "Waiting for doctor review"},
            },
        )
        self.assertEqual(visit_response.status_code, 201, visit_response.text)
        visit_id = visit_response.json()["id"]

        message_response = self.client.post(
            "/messages/",
            json={"visit_id": visit_id, "author": "Patient", "text": "It started yesterday."},
        )
        self.assertEqual(message_response.status_code, 201, message_response.text)
        self.assertEqual(self.client.get(f"/messages/?visit_id={visit_id}").json()[0]["text"], "It started yesterday.")

        report_response = self.client.post(
            "/reports/",
            json={"visit_id": visit_id, "report_name": "Visit draft", "status": "Draft", "summary": "For review."},
        )
        self.assertEqual(report_response.status_code, 201, report_response.text)
        report_id = report_response.json()["id"]
        updated = self.client.put(f"/reports/{report_id}", json={"status": "Pending"})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["status"], "Pending")
        self.assertEqual(self.client.get(f"/visits/{visit_id}").json()["mainConcern"], "Headache")

    def test_confirmation_edits_update_canonical_facts_and_persist_after_reload(self):
        started = self.start_conversation(main_concern="I have a headache.")
        visit_id = started["visit"]["id"]
        turn = started
        question = turn.get("next_question")
        original_medication_answer = "I took Napa Plus and ibuprofen."
        answered_medication_question = False
        for _ in range(35):
            if turn["progress"]["completed"] or not question:
                break
            answer = original_medication_answer if any(term in question.casefold() for term in ("medication", "medicine", "drug", "taking anything", "taken anything")) else "I don't know."
            answered_medication_question = answered_medication_question or answer == original_medication_answer
            response = self.client.post(f"/conversations/{visit_id}/messages", json={"text": answer})
            self.assertEqual(response.status_code, 200, response.text)
            turn = response.json()
            question = turn.get("next_question")
        self.assertTrue(answered_medication_question, "the adaptive interview should include medication history")
        if not turn["progress"]["completed"]:
            completed = self.client.post(f"/conversations/{visit_id}/messages", json={"text": "No, that's all."})
            self.assertEqual(completed.status_code, 200, completed.text)
            turn = completed.json()
        self.assertTrue(turn["progress"]["completed"])

        before = self.client.get(f"/visits/{visit_id}").json()
        self.assertIn("Headache", before["clinicalFacts"]["reportedSymptoms"])
        self.assertTrue(any("onset" in item["label"].casefold() for item in before["clinicalFacts"]["unknownInformation"]))
        self.assertEqual([item["name"] for item in before["clinicalFacts"]["medications"]], ["Napa Plus", "Ibuprofen"])
        original_report_id = turn["draft_report"]["id"]

        confirmed = self.client.post(
            f"/visits/{visit_id}/confirm",
            json={"reviewed_fields": {"Timeline": "Yesterday.", "Headache": "No.", "Medication name": "Napa Extra"}},
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        saved_visit = confirmed.json()["visit"]
        self.assertEqual(saved_visit["onset"], "Yesterday")
        onset_record = next(item for item in saved_visit["notMentioned"] if "onset" in item["label"].casefold())
        self.assertEqual((onset_record["value"], onset_record["status"]), ("Yesterday", "reported"))
        self.assertFalse(any("onset" in item["label"].casefold() for item in saved_visit["clinicalFacts"]["unknownInformation"]))
        self.assertNotIn("Headache", saved_visit["clinicalFacts"]["reportedSymptoms"])
        self.assertIn("Headache", saved_visit["clinicalFacts"]["deniedSymptoms"])
        self.assertNotIn("Headache", {item["label"] for item in saved_visit["clinicalFacts"]["unknownInformation"]})
        self.assertEqual([item["name"] for item in saved_visit["clinicalFacts"]["medications"]], ["Napa Extra", "Ibuprofen"])
        self.assertIn("Napa Extra", confirmed.json()["report"]["summary"])
        self.assertEqual(confirmed.json()["report"]["id"], original_report_id)

        reloaded = self.client.get(f"/visits/{visit_id}").json()
        self.assertEqual(reloaded["onset"], "Yesterday")
        self.assertEqual(reloaded["clinicalFacts"]["deniedSymptoms"], ["Headache"])
        self.assertEqual([item["name"] for item in reloaded["clinicalFacts"]["medications"]], ["Napa Extra", "Ibuprofen"])
        persisted_report = self.client.get(f"/reports/?visit_id={visit_id}").json()[0]
        self.assertEqual(persisted_report["summary"], confirmed.json()["report"]["summary"])
        self.assertIn("Napa Extra", persisted_report["summary"])
        transcript = self.client.get(f"/conversations/{visit_id}").json()["messages"]
        self.assertIn(original_medication_answer, [item["text"] for item in transcript])
        self.assertEqual(transcript[0]["text"], "I have a headache.")

    def test_patient_confirmation_persists_fields_and_refreshes_draft(self):
        started = self.start_conversation(main_concern="Headache reported today")
        visit_id = started["visit"]["id"]
        self.client.post(f"/conversations/{visit_id}/messages", json={"text": "Since this morning"})
        draft_before = self.client.post(f"/conversations/{visit_id}/draft-report")
        self.assertEqual(draft_before.status_code, 201, draft_before.text)
        original_report_id = draft_before.json()["report"]["id"]

        turn = self.client.get(f"/conversations/{visit_id}").json()
        for _ in range(30):
            if turn["messages"][-1]["text"].startswith("Thank you for your patience"):
                break
            response = self.client.post(
                f"/conversations/{visit_id}/messages", json={"text": "I don't know."}
            )
            self.assertEqual(response.status_code, 200, response.text)
            turn = self.client.get(f"/conversations/{visit_id}").json()
        self.assertTrue(turn["messages"][-1]["text"].startswith("Thank you for your patience"))
        completed = self.client.post(f"/conversations/{visit_id}/messages", json={"text": "No, that's all."})
        self.assertEqual(completed.status_code, 200, completed.text)

        confirmation = self.client.post(
            f"/visits/{visit_id}/confirm",
            json={"reviewed_fields": {"Main concern": "Headache, corrected", "Timeline": "Since this morning"}},
        )
        self.assertEqual(confirmation.status_code, 200, confirmation.text)
        self.assertEqual(confirmation.json()["visit"]["status"], "Confirmed")
        self.assertTrue(confirmation.json()["visit"]["review"]["patientConfirmed"])
        self.assertEqual(
            confirmation.json()["visit"]["review"]["patientCorrections"]["Main concern"],
            "Headache, corrected",
        )
        self.assertEqual(confirmation.json()["report"]["id"], original_report_id)
        self.assertIn('Main concern: "Headache, corrected"', confirmation.json()["report"]["summary"])

        reloaded = self.client.get(f"/conversations/{visit_id}").json()
        self.assertEqual(reloaded["messages"][0]["text"], "Headache reported today")
        self.assertGreater(len(reloaded["messages"]), 4)
        self.assertTrue(any(message["text"] == "No, that's all." for message in reloaded["messages"]))
        visits = self.client.get("/visits/").json()
        self.assertEqual(visits[0]["id"], visit_id)
        self.assertTrue(visits[0]["review"]["patientConfirmed"])

    def test_additive_legacy_sqlite_upgrade_preserves_rows_and_links(self):
        self.client.close()
        self.database_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        os.environ["CARETAI_DB_PATH"] = str(self.database_path)
        legacy = sqlite3.connect(self.database_path)
        legacy.executescript(
            """
            CREATE TABLE visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL, mode TEXT NOT NULL, language TEXT NOT NULL,
                status TEXT NOT NULL, duration TEXT, "mainConcern" TEXT NOT NULL,
                onset TEXT NOT NULL, pattern TEXT,
                "reportedInformation" TEXT NOT NULL DEFAULT '[]',
                quotes TEXT NOT NULL DEFAULT '[]', summary TEXT NOT NULL DEFAULT '',
                "notMentioned" TEXT NOT NULL DEFAULT '[]', review TEXT NOT NULL DEFAULT '{}',
                recommendations TEXT, followup TEXT,
                intake_step INTEGER NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
            );
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visit_id INTEGER NOT NULL REFERENCES visits(id),
                author TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visit_id INTEGER NOT NULL REFERENCES visits(id),
                report_name TEXT NOT NULL, status TEXT NOT NULL, summary TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            INSERT INTO visits (id, date, mode, language, status, "mainConcern", onset,
                "reportedInformation", quotes, summary, "notMentioned", review, created_at)
                VALUES (41, '2026-10-20', 'Chat', 'English', 'In Progress', 'test concern',
                'not provided', '["test detail"]', '["test concern"]', 'test summary',
                '[]', '{"status":"Waiting for doctor review"}', '2026-10-20T00:00:00Z');
            INSERT INTO messages (id, visit_id, author, text, created_at)
                VALUES (51, 41, 'Patient', 'test concern', '2026-10-20T00:00:00Z');
            INSERT INTO reports (id, visit_id, report_name, status, summary, created_at, updated_at)
                VALUES (61, 41, 'test draft', 'Draft', 'test summary',
                '2026-10-20T00:00:00Z', '2026-10-20T00:00:00Z');
            """
        )
        legacy.commit()
        legacy.close()
        self.client = TestClient(app)
        registered = self.client.post(
            "/auth/register",
            json={"full_name": "Legacy Owner", "email": "legacy@example.test", "password": "LegacyPass123", "role": "patient"},
        )
        self.assertEqual(registered.status_code, 201, registered.text)
        migrated = sqlite3.connect(self.database_path)
        migrated.execute("UPDATE visits SET owner_id = ? WHERE id = 41", (registered.json()["id"],))
        migrated.commit()
        migrated.close()

        visits = self.client.get("/visits/")
        self.assertEqual(visits.status_code, 200, visits.text)
        visit_id = visits.json()[0]["id"]
        self.assertEqual(str(UUID(visit_id)), visit_id)
        conversation = self.client.get(f"/conversations/{visit_id}")
        self.assertEqual(conversation.status_code, 200, conversation.text)
        self.assertEqual(conversation.json()["messages"][0]["text"], "test concern")
        self.assertEqual(conversation.json()["messages"][0]["visit_id"], visit_id)
        reports = self.client.get(f"/reports/?visit_id={visit_id}")
        self.assertEqual(reports.status_code, 200, reports.text)
        self.assertEqual(reports.json()[0]["summary"], "test summary")
        self.assertEqual(str(UUID(reports.json()[0]["id"])), reports.json()[0]["id"])

        check = sqlite3.connect(self.database_path)
        self.assertEqual(check.execute("SELECT id FROM visits").fetchone()[0], 41)
        self.assertEqual(check.execute("SELECT id FROM messages").fetchone()[0], 51)
        self.assertEqual(check.execute("SELECT id FROM reports").fetchone()[0], 61)
        check.close()

    def test_bengali_prompt_and_validation_errors(self):
        started = self.start_conversation(language="বাংলা", main_concern="কাশি")
        self.assertIn("কাশি কখন শুরু", started["next_question"] )
        self.assertEqual(started["visit"]["language"], "বাংলা")
        persisted = self.client.get(f"/visits/{started['visit']['id']}")
        self.assertEqual(persisted.status_code, 200, persisted.text)

        self.assertEqual(
            self.client.post("/conversations", json={"main_concern": "   "}).status_code,
            422,
        )
        self.assertEqual(
            self.client.post("/conversations/999/messages", json={"text": "reply"}).status_code,
            422,
        )
        self.assertEqual(
            self.client.post("/conversations/00000000-0000-4000-8000-000000000001/messages", json={"text": "reply"}).status_code,
            404,
        )


if __name__ == "__main__":
    unittest.main()

"""Doctor workspace authorization against isolated, fictional accounts only."""

from contextlib import closing
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app


class DoctorAccessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous_path = os.environ.get("CARETAI_DB_PATH")
        self.path = Path(self.temp.name) / "fictional.sqlite3"
        os.environ["CARETAI_DB_PATH"] = str(self.path)
        self.clients = []

    def tearDown(self):
        for client in self.clients:
            client.close()
        if self.previous_path is None:
            os.environ.pop("CARETAI_DB_PATH", None)
        else:
            os.environ["CARETAI_DB_PATH"] = self.previous_path
        self.temp.cleanup()

    def account(self, name, role, **extra):
        client = TestClient(app)
        self.clients.append(client)
        result = client.post("/auth/register", json={"full_name": name, "email": f"fictional{len(self.clients)}@example.test", "password": "Fictional123!", "role": role, **extra})
        self.assertEqual(result.status_code, 201, result.text)
        return client, result.json()["id"]

    def visit(self, client, status, review="Waiting for doctor review", submitted=None, mode="Chat"):
        if submitted is None:
            submitted = status != "In Progress"
        response = client.post("/visits/", json={"date": "2026-01-02", "mode": mode, "language": "English", "status": status, "mainConcern": "Fictional concern", "onset": "Today", "summary": "Fictional summary", "review": {"status": review, "patientConfirmed": submitted}})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def test_doctor_specialty_is_validated_and_persists(self):
        client = TestClient(app)
        self.clients.append(client)
        payload = {"full_name": "Fictional Doctor", "email": "fictional-specialty@example.test", "password": "Fictional123!", "role": "doctor", "specialty": "Cardiology"}
        created = client.post("/auth/register", json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["specialty"], "Cardiology")
        self.assertEqual(client.get("/auth/me").json()["specialty"], "Cardiology")
        client.post("/auth/logout")
        signed_in = client.post("/auth/login", json={"email": payload["email"], "password": payload["password"]})
        self.assertEqual(signed_in.json()["specialty"], "Cardiology")
        invalid = dict(payload, email="fictional-invalid@example.test", specialty="Made up")
        self.assertEqual(client.post("/auth/register", json=invalid).status_code, 422)
        invalid_patient = dict(payload, email="fictional-patient@example.test", role="patient")
        self.assertEqual(client.post("/auth/register", json=invalid_patient).status_code, 422)

    def test_visit_scoped_choice_after_confirmation(self):
        cardiologist, cardiologist_id = self.account("Fictional Cardiology", "doctor", specialty="Cardiology")
        other_doctor, other_id = self.account("Fictional General", "doctor", specialty="General Medicine")
        patient, patient_id = self.account("Fictional Patient", "patient")
        stranger, _ = self.account("Fictional Stranger", "patient")
        chat_id = self.visit(patient, "In Progress", mode="Chat")
        voice_id = self.visit(patient, "In Progress", mode="Voice")
        self.assertEqual(patient.get(f"/visits/{chat_id}/doctor-options").status_code, 409)
        self.assertEqual(stranger.get(f"/visits/{chat_id}/doctor-options").status_code, 404)
        self.assertEqual(cardiologist.get(f"/visits/{chat_id}/doctor-options").status_code, 403)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("UPDATE visits SET completed=1 WHERE id IN (?, ?)", (chat_id, voice_id))
            # Older owner-level permission must not expose an individually assigned visit.
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (other_id, patient_id))
        with patch("app.api.visits.refresh_report_with_ai", new_callable=AsyncMock, return_value=None):
            chat = patient.post(f"/visits/{chat_id}/confirm", json={"reviewed_fields": {}})
            voice = patient.post(f"/visits/{voice_id}/confirm", json={"reviewed_fields": {}})
        self.assertEqual(chat.status_code, 200, chat.text)
        self.assertEqual(voice.status_code, 200, voice.text)
        patient.put(f"/reports/{chat.json()['report']['id']}", json={"summary": "Fictional chat report"})
        patient.put(f"/reports/{voice.json()['report']['id']}", json={"summary": "Fictional voice report"})
        with patch("app.api.visits.suggest_doctor_specialties", new_callable=AsyncMock, return_value=["Cardiology"]) as suggest:
            options = patient.get(f"/visits/{chat_id}/doctor-options")
            self.assertEqual(options.status_code, 200, options.text)
            self.assertEqual([row["id"] for row in options.json()["doctors"]], [cardiologist_id])
            self.assertEqual(suggest.call_args.args[0], "Fictional chat report")
            chosen = patient.post(f"/visits/{chat_id}/doctor", json={"method": "patient", "doctor_id": cardiologist_id})
            self.assertEqual(chosen.status_code, 200, chosen.text)
            auto = patient.post(f"/visits/{voice_id}/doctor", json={"method": "caretai"})
            self.assertEqual(auto.status_code, 200, auto.text)
            self.assertEqual(suggest.call_args.args[0], "Fictional voice report")
        self.assertEqual(auto.json()["assigned"]["id"], cardiologist_id)
        self.assertEqual(patient.post(f"/visits/{chat_id}/doctor", json={"method": "patient", "doctor_id": other_id}).status_code, 409)
        result = cardiologist.get("/doctor/patients").json()
        self.assertEqual({v["id"] for v in result[0]["visits"]}, {chat_id, voice_id})
        self.assertEqual({v["report_summary"] for v in result[0]["visits"]}, {"Fictional chat report", "Fictional voice report"})
        self.assertEqual(other_doctor.get("/doctor/patients").json()[0]["visits"], [])
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM visit_doctor_assignments").fetchone()[0], 2)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_suggestion_failure_never_auto_assigns(self):
        doctor, doctor_id = self.account("Fictional General", "doctor", specialty="General Medicine")
        patient, _ = self.account("Fictional Patient", "patient")
        visit_id = self.visit(patient, "Confirmed")
        with patch("app.api.visits.suggest_doctor_specialties", new_callable=AsyncMock, return_value=None):
            options = patient.get(f"/visits/{visit_id}/doctor-options").json()
            self.assertFalse(options["suggestions_available"])
            self.assertEqual([row["id"] for row in options["doctors"]], [doctor_id])
            self.assertEqual(patient.post(f"/visits/{visit_id}/doctor", json={"method": "caretai"}).status_code, 503)
            self.assertEqual(doctor.get("/doctor/patients").json(), [])
            self.assertEqual(patient.post(f"/visits/{visit_id}/doctor", json={"method": "patient", "doctor_id": doctor_id}).status_code, 200)
        self.assertEqual(patient.get(f"/visits/{visit_id}/doctor-options").json()["assigned"]["id"], doctor_id)

    def test_doctor_can_set_specialty_without_patient_access(self):
        doctor, _ = self.account("Fictional Doctor", "doctor")
        patient, _ = self.account("Fictional Patient", "patient")
        self.assertEqual(patient.put("/auth/specialty", json={"specialty": "Cardiology"}).status_code, 403)
        saved = doctor.put("/auth/specialty", json={"specialty": "Cardiology"})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(doctor.get("/auth/me").json()["specialty"], "Cardiology")
        self.assertEqual(doctor.put("/auth/specialty", json={"specialty": "Not a specialty"}).status_code, 422)
        self.assertEqual(doctor.get("/doctor/patients").json(), [])

    def test_explicit_assignments_and_session_isolation(self):
        doctor, doctor_id = self.account("Doctor Fictional One", "doctor")
        other, other_id = self.account("Doctor Fictional Two", "doctor")
        patient, patient_id = self.account("Patient Fictional One", "patient")
        second, second_id = self.account("Patient Fictional Two", "patient")
        caregiver, caregiver_id = self.account("Caregiver Fictional", "caregiver", patient_name="Child Fictional")
        unsubmitted_id = self.visit(patient, "In Progress")
        false_confirmed_id = self.visit(patient, "Confirmed", submitted=False)
        confirmed_id = self.visit(patient, "Confirmed")
        second_id_visit = self.visit(second, "Confirmed")
        reviewed_id = self.visit(caregiver, "Reviewed", "Reviewed")
        self.assertEqual(doctor.get("/doctor/patients").json(), [])
        self.assertEqual(patient.get("/doctor/patients").status_code, 403)
        anonymous = TestClient(app)
        self.clients.append(anonymous)
        self.assertEqual(anonymous.get("/doctor/patients").status_code, 401)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            for owner in (patient_id, caregiver_id):
                connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, owner))
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (other_id, second_id))
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (patient_id, second_id))
        result = doctor.get("/doctor/patients")
        self.assertEqual(result.status_code, 200, result.text)
        by_id = {item["id"]: item for item in result.json()}
        self.assertEqual(set(by_id), {patient_id, caregiver_id})
        self.assertEqual(by_id[patient_id]["name"], "Patient Fictional One")
        self.assertEqual(by_id[patient_id]["pending_reviews"], 1)
        self.assertEqual(by_id[patient_id]["latest_visit"]["status"], "Confirmed")
        self.assertEqual([v["id"] for v in by_id[patient_id]["visits"]], [confirmed_id])
        self.assertNotIn(unsubmitted_id, result.text)
        self.assertNotIn(false_confirmed_id, result.text)
        self.assertNotIn(second_id_visit, result.text)
        self.assertEqual(by_id[patient_id]["visits"][0]["summary"], "Fictional summary")
        self.assertEqual(by_id[caregiver_id]["name"], "Child Fictional")
        self.assertEqual(by_id[caregiver_id]["pending_reviews"], 0)
        self.assertEqual([v["id"] for v in by_id[caregiver_id]["visits"]], [reviewed_id])
        self.assertEqual([item["id"] for item in other.get("/doctor/patients").json()], [second_id])
        self.assertEqual(doctor.get(f"/visits/{confirmed_id}").status_code, 404)
        self.assertEqual(doctor.get(f"/visits/{unsubmitted_id}").status_code, 404)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("DELETE FROM doctor_patient_assignments WHERE doctor_id=? AND patient_owner_id=?", (doctor_id, patient_id))
        self.assertNotIn(patient_id, {item["id"] for item in doctor.get("/doctor/patients").json()})
        self.assertEqual(len(patient.get("/visits/").json()), 3)

    def test_assigned_patient_with_only_in_progress_visit(self):
        doctor, doctor_id = self.account("Fictional Doctor", "doctor")
        patient, patient_id = self.account("Fictional Patient", "patient")
        self.visit(patient, "In Progress")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, patient_id))
        result = doctor.get("/doctor/patients").json()
        self.assertIsNone(result[0]["latest_visit"])
        self.assertEqual(result[0]["pending_reviews"], 0)

    def test_three_assigned_patients_and_legacy_public_ids(self):
        # A legacy integer primary key receives an additive UUID public ID.
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute('''CREATE TABLE visits (
                id INTEGER PRIMARY KEY, date TEXT NOT NULL, mode TEXT NOT NULL,
                language TEXT NOT NULL, status TEXT NOT NULL, duration TEXT,
                "mainConcern" TEXT NOT NULL, onset TEXT NOT NULL, pattern TEXT,
                "reportedInformation" TEXT NOT NULL DEFAULT '[]', quotes TEXT NOT NULL DEFAULT '[]',
                summary TEXT NOT NULL DEFAULT '', "notMentioned" TEXT NOT NULL DEFAULT '[]',
                review TEXT NOT NULL DEFAULT '{}', recommendations TEXT, followup TEXT,
                created_at TEXT NOT NULL)''')
        doctor, doctor_id = self.account("Fictional Doctor", "doctor")
        expected = {}
        first_patient = None
        for index in range(3):
            patient, patient_id = self.account(f"Fictional Patient {index}", "patient")
            expected[patient_id] = self.visit(patient, "Confirmed")
            if first_patient is None:
                first_patient = (patient, expected[patient_id])
            with closing(sqlite3.connect(self.path)) as connection, connection:
                connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, patient_id))
        result = doctor.get("/doctor/patients")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual({p["id"]: p["visits"][0]["id"] for p in result.json()}, expected)
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM visits WHERE public_id IS NOT NULL").fetchone()[0], 3)
            self.assertEqual(connection.execute("PRAGMA quick_check").fetchone()[0], "ok")
        self.assertEqual(doctor.put("/auth/specialty", json={"specialty": "General Medicine"}).status_code, 200)
        patient_client, public_visit_id = first_patient
        result = patient_client.post(f"/visits/{public_visit_id}/doctor", json={"method": "patient", "doctor_id": doctor_id})
        self.assertEqual(result.status_code, 200, result.text)
        plan = {"revision": 0, "instructions": "Fictional legacy care", "diet": "", "medications": []}
        self.assertEqual(doctor.put(f"/doctor/visits/{public_visit_id}/care", json=plan).status_code, 200)
        self.assertEqual(patient_client.get(f"/doctor/visits/{public_visit_id}/care").json()["plan"]["instructions"], "Fictional legacy care")
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM visit_doctor_assignments").fetchone()[0], 1)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_confirmed_chat_and_voice_report_match_and_submission_time(self):
        doctor, doctor_id = self.account("Fictional Doctor", "doctor")
        patient, patient_id = self.account("Fictional Patient", "patient")
        chat_id = self.visit(patient, "In Progress")
        voice_id = self.visit(patient, "In Progress", mode="Voice")
        legacy_id = self.visit(patient, "Confirmed")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, patient_id))
            connection.execute("UPDATE visits SET completed=1 WHERE id IN (?, ?, ?)", (chat_id, voice_id, legacy_id))
        self.assertEqual([v["id"] for v in doctor.get("/doctor/patients").json()[0]["visits"]], [legacy_id])
        with patch("app.api.visits.refresh_report_with_ai", new_callable=AsyncMock, return_value=None):
            chat = patient.post(f"/visits/{chat_id}/confirm", json={"reviewed_fields": {}})
            voice = patient.post(f"/visits/{voice_id}/confirm", json={"reviewed_fields": {}})
        self.assertEqual(chat.status_code, 200, chat.text)
        self.assertEqual(voice.status_code, 200, voice.text)
        self.assertEqual(patient.put(f"/reports/{chat.json()['report']['id']}", json={"summary": "Fictional chat report"}).status_code, 200)
        self.assertEqual(patient.put(f"/reports/{voice.json()['report']['id']}", json={"summary": "Fictional voice report"}).status_code, 200)
        visits = {v["id"]: v for v in doctor.get("/doctor/patients").json()[0]["visits"]}
        self.assertEqual(visits[chat_id]["mode"], "Chat")
        self.assertEqual(visits[voice_id]["mode"], "Voice")
        self.assertEqual(visits[chat_id]["report_summary"], "Fictional chat report")
        self.assertEqual(visits[voice_id]["report_summary"], "Fictional voice report")
        self.assertTrue(visits[chat_id]["submitted_at"])
        self.assertTrue(visits[voice_id]["submitted_at"])
        self.assertIsNone(visits[legacy_id]["submitted_at"])
        original_timestamp = "2020-01-02T03:04:05+00:00"
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("UPDATE visits SET review=json_set(review, '$.patientConfirmedAt', ?) WHERE id=?", (original_timestamp, chat_id))
        with patch("app.api.visits.refresh_report_with_ai", new_callable=AsyncMock, return_value=None):
            self.assertEqual(patient.post(f"/visits/{chat_id}/confirm", json={"reviewed_fields": {}}).status_code, 200)
            self.assertEqual(patient.post(f"/visits/{legacy_id}/confirm", json={"reviewed_fields": {}}).status_code, 200)
        visits = {v["id"]: v for v in doctor.get("/doctor/patients").json()[0]["visits"]}
        self.assertEqual(visits[chat_id]["submitted_at"], original_timestamp)
        self.assertIsNone(visits[legacy_id]["submitted_at"])

    def test_confirmed_summary_uses_each_visits_saved_corrections(self):
        doctor, doctor_id = self.account("Fictional Doctor", "doctor")
        other, _ = self.account("Fictional Other Doctor", "doctor")
        patient, patient_id = self.account("Fictional Patient", "patient")
        first = self.visit(patient, "In Progress", mode="Chat")
        second = self.visit(patient, "In Progress", mode="Voice")
        legacy = self.visit(patient, "Confirmed")
        empty = self.visit(patient, "Confirmed")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, patient_id))
            connection.execute("UPDATE visits SET completed=1 WHERE id IN (?, ?)", (first, second))
            connection.execute("UPDATE visits SET review=json_remove(review, '$.patientCorrections') WHERE id=?", (legacy,))
            connection.execute("UPDATE visits SET summary='' WHERE id=?", (empty,))
        with patch("app.api.visits.refresh_report_with_ai", new_callable=AsyncMock, return_value=None):
            one = patient.post(f"/visits/{first}/confirm", json={"reviewed_fields": {"Main concern": "Fictional corrected headache", "Timeline": "Five days, not one"}})
            two = patient.post(f"/visits/{second}/confirm", json={"reviewed_fields": {"Main concern": "Fictional corrected cough"}})
        self.assertEqual(one.status_code, 200, one.text)
        self.assertEqual(two.status_code, 200, two.text)
        response = doctor.get("/doctor/patients")
        self.assertEqual(response.status_code, 200, response.text)
        visits = {item["id"]: item for item in response.json()[0]["visits"]}
        self.assertEqual(visits[first]["confirmed_summary"]["reviewed_fields"]["Timeline"], "Five days, not one")
        self.assertEqual(visits[first]["confirmed_summary"]["reviewed_fields"]["Main concern"], "Fictional corrected headache")
        self.assertEqual(visits[second]["confirmed_summary"]["reviewed_fields"]["Main concern"], "Fictional corrected cough")
        self.assertNotIn("Fictional corrected cough", str(visits[first]["confirmed_summary"]))
        self.assertNotIn("Fictional corrected headache", str(visits[second]["confirmed_summary"]))
        self.assertIsNone(visits[legacy]["confirmed_summary"])
        self.assertIsNone(visits[empty]["confirmed_summary"])
        self.assertEqual(other.get("/doctor/patients").json(), [])

    def test_visit_care_and_conversation_are_scoped_and_persisted(self):
        doctor, doctor_id = self.account("Fictional Doctor", "doctor")
        other, other_id = self.account("Fictional Other", "doctor")
        patient, patient_id = self.account("Fictional Patient", "patient")
        stranger, _ = self.account("Fictional Stranger", "patient")
        visit_id = self.visit(patient, "Confirmed")
        other_visit = self.visit(patient, "Confirmed", mode="Voice")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, patient_id))
            connection.execute("INSERT INTO visit_doctor_assignments VALUES (?, ?, 'patient', datetime('now'))", (other_visit, other_id))
            connection.execute("INSERT INTO messages VALUES (?, ?, ?, ?, datetime('now'))", ("fictional-message", visit_id, "Patient", "Fictional original answer"))
        base = f"/doctor/visits/{visit_id}"
        self.assertIn("Fictional original answer", doctor.get(base + "/conversation").text)
        self.assertEqual(patient.get(base + "/conversation").status_code, 403)
        self.assertEqual(other.get(base + "/conversation").status_code, 404)
        self.assertEqual(doctor.get(f"/doctor/visits/{other_visit}/care").status_code, 404)
        self.assertEqual(stranger.get(base + "/care").status_code, 404)
        self.assertEqual(doctor.get(base + "/care").json(), {"plan": None, "requests": []})
        payload = {"revision": 0, "instructions": "Fictional instructions", "diet": "Fictional diet", "medications": [{"name": "Fictional medicine", "instructions": "Fictional schedule"}]}
        self.assertEqual(patient.put(base + "/care", json=payload).status_code, 403)
        saved = doctor.put(base + "/care", json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["plan"]["revision"], 1)
        self.assertEqual(doctor.put(base + "/care", json=payload).status_code, 409)
        self.assertEqual(patient.get(base + "/care").json()["plan"]["medications"][0]["name"], "Fictional medicine")
        for kind in ("test", "report", "comment"):
            response = doctor.post(base + "/requests", json={"kind": kind, "title": f"Fictional {kind}", "instructions": "Please provide fictional information"})
            self.assertEqual(response.status_code, 201, response.text)
        requests = patient.get(base + "/care").json()["requests"]
        self.assertEqual({r["kind"] for r in requests}, {"test", "report", "comment"})
        test_request = next(r for r in requests if r["kind"] == "test")
        response_path = base + f"/requests/{test_request['id']}/response"
        self.assertEqual(stranger.post(response_path, json={"response": "wrong person"}).status_code, 404)
        self.assertEqual(doctor.post(response_path, json={"response": "wrong role"}).status_code, 403)
        self.assertEqual(patient.post(response_path, json={"response": "Fictional result"}).status_code, 200)
        self.assertEqual(patient.post(response_path, json={"response": "overwrite"}).status_code, 409)
        readback = doctor.get(base + "/care").json()
        self.assertEqual(next(r for r in readback["requests"] if r["id"] == test_request["id"])["response"], "Fictional result")
        self.assertNotIn("Fictional result", str(other.get(f"/doctor/visits/{other_visit}/care").json()))
        for item in requests:
            if item["kind"] != "test":
                self.assertEqual(patient.post(base + f"/requests/{item['id']}/response", json={"response": "Fictional reply"}).status_code, 200)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("DELETE FROM doctor_patient_assignments WHERE doctor_id=? AND patient_owner_id=?", (doctor_id, patient_id))
        self.assertEqual(doctor.get(base + "/care").status_code, 404)
        self.assertEqual(doctor.get(base + "/conversation").status_code, 404)
        self.assertEqual(patient.get(base + "/care").status_code, 200)
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_review_completion_keeps_patient_care_and_request_open(self):
        doctor, doctor_id = self.account("Fictional Doctor", "doctor")
        other, _ = self.account("Fictional Other Doctor", "doctor")
        patient, patient_id = self.account("Fictional Patient", "patient")
        stranger, _ = self.account("Fictional Stranger", "patient")
        visit_id = self.visit(patient, "Confirmed")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, patient_id))
        base = f"/doctor/visits/{visit_id}"
        medication = {"name": "Fictional medicine", "dose_size": "2.5", "dose_unit": "mg", "morning": "1", "noon": "0", "night": "1", "instructions": "Fictional directions"}
        plan = {"revision": 0, "instructions": "", "diet": "", "medications": [medication]}
        self.assertEqual(doctor.put(base + "/care", json=plan).status_code, 200)
        created = doctor.post(base + "/requests", json={"kind": "test", "title": "Fictional test", "instructions": "Attach the fictional result"})
        self.assertEqual(created.status_code, 201)
        request_id = created.json()["requests"][0]["id"]
        self.assertEqual(other.post(base + "/review").status_code, 404)
        self.assertEqual(patient.post(base + "/review").status_code, 403)
        self.assertEqual(stranger.get(base + "/care").status_code, 404)
        self.assertEqual(doctor.get("/doctor/patients").json()[0]["pending_reviews"], 1)
        reviewed = doctor.post(base + "/review")
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(reviewed.json()["status"], "Reviewed")
        self.assertEqual(reviewed.json()["review"]["doctor"], "Fictional Doctor")
        self.assertEqual(doctor.post(base + "/review").json(), reviewed.json())
        directory = doctor.get("/doctor/patients").json()[0]
        self.assertEqual(directory["pending_reviews"], 0)
        self.assertEqual(directory["visits"][0]["review_status"], "Reviewed")
        visible_visit = next(item for item in patient.get("/visits/").json() if item["id"] == visit_id)
        self.assertEqual(visible_visit["status"], "Reviewed")
        self.assertTrue(visible_visit["review"]["patientConfirmed"])
        care = patient.get(base + "/care").json()
        self.assertEqual(care["plan"]["medications"], [medication])
        request = next(item for item in care["requests"] if item["id"] == request_id)
        self.assertEqual(request["kind"], "test")
        self.assertIsNone(request["response"])
        self.assertEqual(request["attachments"], [])
        uploaded = patient.post(base + f"/requests/{request_id}/attachments", params={"filename": "fictional.pdf"}, content=b"%PDF-1.4\nfictional\n%%EOF\n", headers={"Content-Type": "application/pdf"})
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        self.assertEqual(patient.post(f"/visits/{visit_id}/confirm", json={"reviewed_fields": {}}).status_code, 409)
        self.assertEqual(patient.get(f"/visits/{visit_id}").json()["status"], "Reviewed")

    def test_structured_medications_and_legacy_plans_round_trip(self):
        doctor, doctor_id = self.account("Fictional Doctor", "doctor")
        patient, patient_id = self.account("Fictional Patient", "patient")
        visit_id = self.visit(patient, "Confirmed")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, patient_id))
        endpoint = f"/doctor/visits/{visit_id}/care"
        legacy = {"name": "Fictional legacy medicine", "instructions": "Original fictional directions"}
        payload = {"revision": 0, "instructions": "", "diet": "", "medications": [legacy]}
        self.assertEqual(doctor.put(endpoint, json=payload).status_code, 200)
        # Simulate an existing row written before structured medication fields existed.
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("UPDATE visit_care_plans SET medications=? WHERE visit_id=?", (json.dumps([legacy]), visit_id))
        self.assertEqual(patient.get(endpoint).json()["plan"]["medications"][0], legacy)
        structured = {"name": "Fictional new medicine", "dose_size": "2.5", "dose_unit": "mg", "morning": "1", "noon": "0", "night": "0.5", "instructions": "Fictional directions"}
        payload = {"revision": 1, "instructions": "", "diet": "", "medications": [legacy, structured]}
        saved = doctor.put(endpoint, json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        for client in (doctor, patient):
            meds = client.get(endpoint).json()["plan"]["medications"]
            self.assertEqual(meds[0]["instructions"], legacy["instructions"])
            self.assertEqual([meds[0][key] for key in ("dose_size", "dose_unit", "morning", "noon", "night")], [""] * 5)
            self.assertEqual(meds[1], structured)
        for changes in ({"dose_unit": ""}, {"dose_size": "0"}, {"morning": "-1"}, {"noon": ""}, {"night": "1e3"}):
            invalid = {**payload, "revision": 2, "medications": [{**structured, **changes}]}
            self.assertEqual(doctor.put(endpoint, json=invalid).status_code, 422, changes)
        self.assertEqual(patient.get(endpoint).json()["plan"]["revision"], 2)
        blank_schedule = {**structured, "morning": "", "noon": "", "night": ""}
        saved = doctor.put(endpoint, json={**payload, "revision": 2, "medications": [blank_schedule]})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(patient.get(endpoint).json()["plan"]["medications"][0], blank_schedule)

    def test_request_attachments_are_private_bounded_and_scoped(self):
        doctor, doctor_id = self.account("Fictional Doctor", "doctor")
        other, _ = self.account("Fictional Other", "doctor")
        patient, patient_id = self.account("Fictional Patient", "patient")
        stranger, _ = self.account("Fictional Stranger", "patient")
        visit_id = self.visit(patient, "Confirmed")
        other_visit = self.visit(patient, "Confirmed")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, patient_id))
        base = f"/doctor/visits/{visit_id}"
        created = doctor.post(base + "/requests", json={"kind": "report", "title": "Fictional report", "instructions": "Please attach it"}).json()
        request_id = created["requests"][0]["id"]
        endpoint = base + f"/requests/{request_id}/attachments"
        pdf = b"%PDF-1.4\n% fictional test document\n%%EOF\n"
        headers = {"content-type": "application/pdf"}
        self.assertEqual(stranger.post(endpoint, params={"filename": "fictional.pdf"}, content=pdf, headers=headers).status_code, 404)
        self.assertEqual(doctor.post(endpoint, params={"filename": "fictional.pdf"}, content=pdf, headers=headers).status_code, 403)
        self.assertEqual(patient.post(endpoint, params={"filename": "../unsafe.pdf"}, content=pdf, headers=headers).status_code, 400)
        self.assertEqual(patient.post(endpoint, params={"filename": "fictional.pdf"}, content=b"not a pdf", headers=headers).status_code, 415)
        self.assertEqual(patient.post(endpoint, params={"filename": "fictional.exe"}, content=pdf, headers=headers).status_code, 415)
        self.assertEqual(patient.post(endpoint, params={"filename": "fictional.pdf"}, content=b"x" * (5 * 1024 * 1024 + 1), headers=headers).status_code, 413)
        self.assertEqual(patient.post(f"/doctor/visits/{other_visit}/requests/{request_id}/attachments", params={"filename": "fictional.pdf"}, content=pdf, headers=headers).status_code, 404)
        upload = patient.post(endpoint, params={"filename": "fictional.pdf"}, content=pdf, headers=headers)
        self.assertEqual(upload.status_code, 201, upload.text)
        file_id = upload.json()["requests"][0]["attachments"][0]["id"]
        download = endpoint + f"/{file_id}"
        retrieved = doctor.get(download)
        self.assertEqual(retrieved.status_code, 200)
        self.assertEqual(retrieved.content, pdf)
        self.assertEqual(retrieved.headers["x-content-type-options"], "nosniff")
        self.assertIn("attachment;", retrieved.headers["content-disposition"])
        viewed = doctor.get(download, params={"view": "true"})
        self.assertEqual(viewed.status_code, 200)
        self.assertEqual(viewed.content, pdf)
        self.assertIn("inline;", viewed.headers["content-disposition"])
        self.assertIn("sandbox", viewed.headers["content-security-policy"])
        self.assertEqual(viewed.headers["x-frame-options"], "DENY")
        self.assertEqual(patient.get(download).content, pdf)
        self.assertEqual(other.get(download).status_code, 404)
        self.assertEqual(other.get(download, params={"view": "true"}).status_code, 404)
        self.assertEqual(stranger.get(download, params={"view": "true"}).status_code, 404)
        directory = doctor.get("/doctor/patients").json()[0]
        self.assertEqual({v["id"]: v["patient_attachment_count"] for v in directory["visits"]}, {visit_id: 1, other_visit: 0})
        self.assertEqual(other.get("/doctor/patients").json(), [])
        self.assertEqual(patient.get(base + "/care").json()["requests"][0]["attachments"][0]["id"], file_id)
        with closing(sqlite3.connect(self.path)) as connection:
            persisted = connection.execute("SELECT r.visit_id, a.request_id, a.content FROM visit_request_attachments a JOIN visit_care_requests r ON r.id=a.request_id WHERE a.id=?", (file_id,)).fetchone()
            self.assertEqual(persisted, (visit_id, request_id, pdf))
        self.assertEqual(stranger.get(download).status_code, 404)
        self.assertEqual(doctor.get(f"/doctor/visits/{other_visit}/requests/{request_id}/attachments/{file_id}").status_code, 404)
        test_request = doctor.post(base + "/requests", json={"kind": "test", "title": "Fictional test", "instructions": "Please attach the result"}).json()["requests"][0]
        test_endpoint = base + f"/requests/{test_request['id']}/attachments"
        test_upload = patient.post(test_endpoint, params={"filename": "fictional-result.pdf"}, content=pdf, headers=headers)
        self.assertEqual(test_upload.status_code, 201, test_upload.text)
        test_file_id = next(item for item in test_upload.json()["requests"] if item["id"] == test_request["id"])["attachments"][0]["id"]
        self.assertEqual(doctor.get(test_endpoint + f"/{test_file_id}").content, pdf)
        for _ in range(4):
            self.assertEqual(patient.post(endpoint, params={"filename": "fictional.pdf"}, content=pdf, headers=headers).status_code, 201)
        self.assertEqual(patient.post(endpoint, params={"filename": "fictional.pdf"}, content=pdf, headers=headers).status_code, 409)
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_actual_confirmation_and_invalid_review_fail_closed(self):
        doctor, doctor_id = self.account("Fictional Doctor", "doctor")
        patient, patient_id = self.account("Fictional Patient", "patient")
        visit_id = self.visit(patient, "In Progress")
        malformed_id = self.visit(patient, "Confirmed")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("INSERT INTO doctor_patient_assignments VALUES (?, ?, datetime('now'))", (doctor_id, patient_id))
            connection.execute("UPDATE visits SET completed=1 WHERE id=?", (visit_id,))
            connection.execute("UPDATE visits SET review='not json' WHERE id=?", (malformed_id,))
        self.assertEqual(doctor.get("/doctor/patients").json()[0]["visits"], [])
        with patch("app.api.visits.refresh_report_with_ai", new_callable=AsyncMock, return_value=None):
            confirmed = patient.post(f"/visits/{visit_id}/confirm", json={"reviewed_fields": {}})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        result = doctor.get("/doctor/patients")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual([v["id"] for v in result.json()[0]["visits"]], [visit_id])
        self.assertEqual(result.json()[0]["pending_reviews"], 1)


if __name__ == "__main__":
    unittest.main()

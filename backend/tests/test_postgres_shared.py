"""Opt-in Postgres integration checks; LOCAL disposable database and fictional data only.

Install backend/supabase_caretai.sql into an empty local test database first.
Set CARETAI_TEST_POSTGRES_URL to a localhost PostgreSQL URL to run these tests.
Never point this test at a shared or production database.
"""
import os
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database.client import database_connection
from app.main import app


TEST_URL = os.getenv("CARETAI_TEST_POSTGRES_URL", "")


@unittest.skipUnless(TEST_URL, "Set CARETAI_TEST_POSTGRES_URL for a disposable local Postgres database")
class SharedPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parsed = urlsplit(TEST_URL)
        if (parsed.scheme not in ("postgres", "postgresql")
            or parsed.hostname not in ("localhost", "127.0.0.1", "::1")
            or {"host", "hostaddr"} & parse_qs(parsed.query).keys()):
            raise RuntimeError("Postgres tests only accept a disposable localhost database")

    def setUp(self):
        self.env = patch.dict(os.environ, {"CARETAI_DB_BACKEND": "postgres", "CARETAI_DATABASE_URL": TEST_URL, "CARETAI_AI_ENABLED": "false"})
        self.env.start()
        self.patient = TestClient(app)
        self.other_instance = TestClient(app)
        self.doctor = TestClient(app)
        self.stranger = TestClient(app)
        self.clients = [self.patient, self.other_instance, self.doctor, self.stranger]
        self.suffix = uuid4().hex

    def tearDown(self):
        for client in self.clients:
            client.close()
        self.env.stop()

    def register(self, client, role, **extra):
        result = client.post("/auth/register", json={"full_name": "Fictional " + role, "email": role + self.suffix + "@example.test", "password": "Fictional123!", "role": role, **extra})
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()["id"]

    def test_shared_sessions_visits_and_doctor_care(self):
        self.register(self.patient, "patient")
        doctor_id = self.register(self.doctor, "doctor", specialty="Cardiology")
        # Another backend client can authenticate and read records created by the first.
        login = self.other_instance.post("/auth/login", json={"email": "patient" + self.suffix + "@example.test", "password": "Fictional123!"})
        self.assertEqual(login.status_code, 200, login.text)
        duplicate = self.stranger.post("/auth/register", json={"full_name": "Fictional Duplicate", "email": "patient" + self.suffix + "@example.test", "password": "Fictional123!", "role": "patient"})
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        stranger = self.stranger.post("/auth/register", json={"full_name": "Fictional Stranger", "email": "stranger" + self.suffix + "@example.test", "password": "Fictional123!", "role": "patient"})
        self.assertEqual(stranger.status_code, 201, stranger.text)
        created = self.patient.post("/visits/", json={"date": "2026-01-02", "mode": "Chat", "language": "English", "status": "Confirmed", "mainConcern": "Fictional concern", "onset": "Today", "summary": "Fictional summary", "review": {"status": "Waiting for doctor review", "patientConfirmed": True}})
        self.assertEqual(created.status_code, 201, created.text)
        visit_id = created.json()["id"]
        listed = self.other_instance.get("/visits/")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertIn(visit_id, [v["id"] for v in listed.json()])
        options = self.other_instance.get(f"/visits/{visit_id}/doctor-options")
        self.assertEqual(options.status_code, 200, options.text)
        selected = self.patient.post(f"/visits/{visit_id}/doctor", json={"method": "patient", "doctor_id": doctor_id})
        self.assertEqual(selected.status_code, 200, selected.text)
        directory = self.doctor.get("/doctor/patients")
        self.assertEqual(directory.status_code, 200, directory.text)
        self.assertEqual(directory.json()[0]["visits"][0]["id"], visit_id)
        care = self.doctor.put(f"/doctor/visits/{visit_id}/care", json={"revision": 0, "instructions": "Fictional instructions", "diet": "Fictional diet", "medications": []})
        self.assertEqual(care.status_code, 200, care.text)
        self.assertEqual(self.other_instance.get(f"/doctor/visits/{visit_id}/care").json()["plan"]["revision"], 1)
        stale = self.doctor.put(f"/doctor/visits/{visit_id}/care", json={"revision": 0, "instructions": "Old", "diet": "Old", "medications": []})
        self.assertEqual(stale.status_code, 409, stale.text)
        second_doctor = TestClient(app)
        self.clients.append(second_doctor)
        second_doctor.cookies.set("caretai_session", self.doctor.cookies.get("caretai_session"))
        def update(client):
            return client.put(f"/doctor/visits/{visit_id}/care", json={"revision": 1, "instructions": "Concurrent fictional update", "diet": "Fictional", "medications": []}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(update, [self.doctor, second_doctor])), [200, 409])
        request = self.doctor.post(f"/doctor/visits/{visit_id}/requests", json={"kind": "report", "title": "Fictional report", "instructions": "Attach a fictional file"})
        self.assertEqual(request.status_code, 201, request.text)
        request_id = request.json()["requests"][0]["id"]
        upload = self.patient.post(f"/doctor/visits/{visit_id}/requests/{request_id}/attachments?filename=fictional.pdf", content=b"%PDF-1.4\nfictional\n%%EOF", headers={"content-type": "application/pdf"})
        self.assertEqual(upload.status_code, 201, upload.text)
        self.assertEqual(len(upload.json()["requests"][0]["attachments"]), 1)
        self.assertEqual(self.stranger.get(f"/doctor/visits/{visit_id}/care").status_code, 404)
        attachment_id = upload.json()["requests"][0]["attachments"][0]["id"]
        download = self.doctor.get(f"/doctor/visits/{visit_id}/requests/{request_id}/attachments/{attachment_id}")
        self.assertEqual(download.status_code, 200, download.text)
        self.assertEqual(download.content, b"%PDF-1.4\nfictional\n%%EOF")

    def test_conversation_shared_between_clients(self):
        self.register(self.patient, "patient")
        login = self.other_instance.post("/auth/login", json={"email": "patient" + self.suffix + "@example.test", "password": "Fictional123!"})
        self.assertEqual(login.status_code, 200, login.text)
        started = self.patient.post("/conversations", json={"main_concern": "Fictional cough", "reporter": "Patient"})
        self.assertEqual(started.status_code, 201, started.text)
        visit_id = started.json()["visit"]["id"]
        answered = self.other_instance.post(f"/conversations/{visit_id}/messages", json={"text": "Fictional answer"})
        self.assertEqual(answered.status_code, 200, answered.text)
        reread = self.patient.get(f"/conversations/{visit_id}")
        self.assertEqual(reread.status_code, 200, reread.text)
        self.assertIn("Fictional answer", [m["text"] for m in reread.json()["messages"]])
        draft = self.patient.post(f"/conversations/{visit_id}/draft-report")
        self.assertEqual(draft.status_code, 201, draft.text)
        self.assertEqual(self.other_instance.get(f"/conversations/{visit_id}").status_code, 200)

    def test_transaction_rollback(self):
        with self.assertRaisesRegex(RuntimeError, "fictional rollback"):
            with database_connection() as connection:
                connection.execute("INSERT INTO users (id, full_name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?, ?)", (self.suffix, "Fictional", self.suffix + "@example.test", "fictional", "patient", "2026-01-01"))
                raise RuntimeError("fictional rollback")
        with database_connection() as connection:
            self.assertIsNone(connection.execute("SELECT id FROM users WHERE id=?", (self.suffix,)).fetchone())

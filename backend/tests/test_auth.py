"""End-to-end checks for database-backed account and session authentication."""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app


class AuthenticationWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "auth.sqlite3"
        self.previous_database_path = os.environ.get("CARETAI_DB_PATH")
        os.environ["CARETAI_DB_PATH"] = str(self.database_path)
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        if self.previous_database_path is None:
            os.environ.pop("CARETAI_DB_PATH", None)
        else:
            os.environ["CARETAI_DB_PATH"] = self.previous_database_path
        self.temp_dir.cleanup()

    def test_complete_registration_login_refresh_logout_and_protection(self):
        credentials = {
            "full_name": "Avery Patient",
            "email": "  Avery.Patient@Example.Test ",
            "password": "SecurePass123",
            "role": "patient",
        }
        registered = self.client.post("/auth/register", json=credentials)
        self.assertEqual(registered.status_code, 201, registered.text)
        self.assertEqual(registered.json()["email"], "avery.patient@example.test")
        self.assertNotIn("password", registered.json())
        self.assertNotIn("password_hash", registered.json())
        cookie = self.client.cookies.get("caretai_session")
        self.assertTrue(cookie)
        self.assertTrue(registered.headers.get("set-cookie", "").lower().find("httponly") >= 0)

        with sqlite3.connect(self.database_path) as connection:
            stored_hash = connection.execute("SELECT password_hash FROM users WHERE email = ?", ("avery.patient@example.test",)).fetchone()[0]
            self.assertNotEqual(stored_hash, credentials["password"])
            self.assertTrue(stored_hash.startswith("pbkdf2_sha256$"))
            self.assertNotEqual(connection.execute("SELECT token_hash FROM auth_sessions").fetchone()[0], cookie)
        connection.close()

        duplicate = self.client.post("/auth/register", json={**credentials, "email": "AVERY.PATIENT@example.test"})
        self.assertEqual(duplicate.status_code, 409, duplicate.text)

        # A fresh client has no in-memory login state; the DB-backed cookie authenticates it.
        refreshed_client = TestClient(app)
        refreshed_client.cookies.set("caretai_session", cookie)
        refreshed = refreshed_client.get("/auth/me")
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertEqual(refreshed.json()["id"], registered.json()["id"])
        refreshed_client.close()

        self.client.post("/auth/logout")
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        self.assertEqual(self.client.get("/visits/").status_code, 401)

        good_login = self.client.post(
            "/auth/login",
            json={"email": "AVERY.PATIENT@example.test", "password": credentials["password"]},
        )
        self.assertEqual(good_login.status_code, 200, good_login.text)
        self.assertEqual(self.client.get("/auth/me").status_code, 200)
        bad_login = self.client.post(
            "/auth/login",
            json={"email": "avery.patient@example.test", "password": "WrongPass123"},
        )
        self.assertEqual(bad_login.status_code, 401, bad_login.text)
        self.assertEqual(self.client.get("/auth/me").status_code, 200)

        self.client.post("/auth/logout")
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

    def test_registration_validates_email_and_password(self):
        invalid_email = self.client.post(
            "/auth/register",
            json={"full_name": "Test User", "email": "invalid-email", "password": "SecurePass123", "role": "patient"},
        )
        self.assertEqual(invalid_email.status_code, 422)
        weak_password = self.client.post(
            "/auth/register",
            json={"full_name": "Test User", "email": "valid@example.test", "password": "password", "role": "patient"},
        )
        self.assertEqual(weak_password.status_code, 422)

    def test_expired_sessions_are_rejected_and_removed(self):
        registered = self.client.post(
            "/auth/register",
            json={"full_name": "Expired User", "email": "expired@example.test", "password": "ExpirePass123", "role": "patient"},
        )
        self.assertEqual(registered.status_code, 201, registered.text)
        connection = sqlite3.connect(self.database_path)
        connection.execute(
            "UPDATE auth_sessions SET expires_at = ? WHERE user_id = ?",
            ("2000-01-01T00:00:00+00:00", registered.json()["id"]),
        )
        connection.commit()
        connection.close()

        expired = self.client.get("/auth/me")
        self.assertEqual(expired.status_code, 401)
        connection = sqlite3.connect(self.database_path)
        remaining = connection.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0]
        connection.close()
        self.assertEqual(remaining, 0)

    def test_authenticated_visit_workflow_survives_refresh_logout_and_isolation(self):
        credentials = {
            "full_name": "Isolated Patient A",
            "email": "workflow-a@example.test",
            "password": "WorkflowPass123",
            "role": "patient",
        }
        registered = self.client.post("/auth/register", json=credentials)
        self.assertEqual(registered.status_code, 201, registered.text)
        self.client.post("/auth/logout")
        login = self.client.post(
            "/auth/login",
            json={"email": credentials["email"], "password": credentials["password"]},
        )
        self.assertEqual(login.status_code, 200, login.text)
        patient_a_id = login.json()["id"]
        session_cookie = self.client.cookies.get("caretai_session")
        self.assertTrue(session_cookie)

        with (
            patch(
                "app.api.conversations.suggest_initial_question",
                new=AsyncMock(return_value={
                    "action": "ask_question",
                    "topic": "headache_onset",
                    "question": "When did it begin?",
                }),
            ),
            patch(
                "app.api.conversations.suggest_followup_question",
                new=AsyncMock(return_value={
                    "action": "ask_question",
                    "topic": "headache_pattern",
                    "question": "How has it changed?",
                }),
            ),
            patch(
                "app.api.conversations.refresh_report_with_ai",
                new=AsyncMock(return_value=None),
            ),
        ):
            started = self.client.post(
                "/conversations",
                json={
                    "main_concern": "A fictional headache",
                    "mode": "Chat",
                    "language": "English",
                    "reporter": "Patient",
                },
            )
            self.assertEqual(started.status_code, 201, started.text)
            visit_id = started.json()["visit"]["id"]
            self.assertEqual(started.json()["visit"]["owner_id"], patient_a_id)

            sent = self.client.post(
                f"/conversations/{visit_id}/messages",
                json={"text": "It began yesterday."},
            )
            self.assertEqual(sent.status_code, 200, sent.text)
            self.assertEqual(sent.json()["message"]["text"], "It began yesterday.")

            visits = self.client.get("/visits/")
            self.assertEqual(visits.status_code, 200, visits.text)
            self.assertEqual([item["id"] for item in visits.json()], [visit_id])
            saved = self.client.get(f"/conversations/{visit_id}")
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertIn(
                "It began yesterday.",
                [message["text"] for message in saved.json()["messages"]],
            )
            self.assertEqual(self.client.get(f"/visits/{visit_id}").status_code, 200)

            # A new client models a browser refresh while retaining only its cookie.
            refreshed_client = TestClient(app)
            refreshed_client.cookies.set("caretai_session", session_cookie)
            refreshed_user = refreshed_client.get("/auth/me")
            self.assertEqual(refreshed_user.status_code, 200, refreshed_user.text)
            self.assertEqual(refreshed_user.json()["id"], patient_a_id)
            self.assertEqual(
                [item["id"] for item in refreshed_client.get("/visits/").json()],
                [visit_id],
            )
            self.assertEqual(
                refreshed_client.get(f"/conversations/{visit_id}").status_code,
                200,
            )

            # Keep a second copy of the token to prove server-side revocation,
            # not just deletion from the logging-out client's cookie jar.
            session_probe = TestClient(app)
            session_probe.cookies.set("caretai_session", session_cookie)
            self.assertEqual(session_probe.get("/auth/me").status_code, 200)
            logout = self.client.post("/auth/logout")
            self.assertEqual(logout.status_code, 204)
            cleared_cookie = logout.headers.get("set-cookie", "").lower()
            self.assertIn("max-age=0", cleared_cookie)
            self.assertIn("httponly", cleared_cookie)
            self.assertEqual(session_probe.get("/auth/me").status_code, 401)
            self.assertEqual(session_probe.get("/visits/").status_code, 401)
            self.assertEqual(
                session_probe.post(
                    "/conversations", json={"main_concern": "A fictional headache"}
                ).status_code,
                401,
            )
            self.assertEqual(
                session_probe.get(f"/messages/?visit_id={visit_id}").status_code,
                401,
            )
            self.assertEqual(
                session_probe.get(f"/reports/?visit_id={visit_id}").status_code,
                401,
            )
            refreshed_client.close()
            session_probe.close()

        # Account B has its own independent session and cannot read A's records.
        second_client = TestClient(app)
        second = second_client.post(
            "/auth/register",
            json={
                "full_name": "Isolated Patient B",
                "email": "workflow-b@example.test",
                "password": "WorkflowPass456",
                "role": "patient",
            },
        )
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(second_client.get("/visits/").json(), [])
        self.assertEqual(second_client.get(f"/visits/{visit_id}").status_code, 404)
        self.assertEqual(second_client.get(f"/conversations/{visit_id}").status_code, 404)
        self.assertEqual(second_client.get(f"/messages/?visit_id={visit_id}").status_code, 404)
        self.assertEqual(second_client.get(f"/reports/?visit_id={visit_id}").status_code, 404)
        second_client.close()

    def test_protected_data_is_scoped_to_account(self):
        first = self.client.post(
            "/auth/register",
            json={
                "full_name": "Patient A",
                "email": "first@example.test",
                "password": "FirstPass123",
                "role": "patient",
                "date_of_birth": "2001-07-10",
            },
        )
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.json()["full_name"], "Patient A")
        self.assertEqual(first.json()["date_of_birth"], "2001-07-10")
        visit = self.client.post("/visits/", json={
            "date": "2026-11-02", "mode": "Chat", "language": "English",
            "status": "In Progress", "mainConcern": "Headache", "onset": "Today",
            "reportedInformation": [], "quotes": [], "summary": "", "notMentioned": [],
            "review": {"status": "Waiting for doctor review"},
        })
        self.assertEqual(visit.status_code, 201, visit.text)
        visit_id = visit.json()["id"]

        self.client.post("/auth/logout")
        second = self.client.post(
            "/auth/register",
            json={"full_name": "Patient B", "email": "second@example.test", "password": "SecondPass123", "role": "patient"},
        )
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(second.json()["full_name"], "Patient B")
        self.assertIsNone(second.json()["date_of_birth"])

        self.client.post("/auth/logout")
        patient_a_login = self.client.post(
            "/auth/login", json={"email": "first@example.test", "password": "FirstPass123"}
        )
        self.assertEqual(patient_a_login.status_code, 200, patient_a_login.text)
        self.assertEqual(patient_a_login.json()["full_name"], "Patient A")
        self.assertEqual(patient_a_login.json()["date_of_birth"], "2001-07-10")
        self.assertEqual([item["id"] for item in self.client.get("/visits/").json()], [visit_id])

        self.client.post("/auth/logout")
        patient_b_login = self.client.post(
            "/auth/login", json={"email": "second@example.test", "password": "SecondPass123"}
        )
        self.assertEqual(patient_b_login.status_code, 200, patient_b_login.text)
        self.assertEqual(patient_b_login.json()["full_name"], "Patient B")
        self.assertIsNone(patient_b_login.json()["date_of_birth"])
        current_user = self.client.get("/auth/me")
        self.assertEqual(current_user.status_code, 200, current_user.text)
        self.assertEqual(current_user.json()["full_name"], "Patient B")
        self.assertIsNone(current_user.json()["date_of_birth"])
        self.assertEqual(self.client.get("/visits/").json(), [])
        self.assertEqual(self.client.get(f"/visits/{visit_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/conversations/{visit_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/messages/?visit_id={visit_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/reports/?visit_id={visit_id}").status_code, 404)

    def test_caregiver_registration_persists_patient_identity_in_account_profile(self):
        registered = self.client.post(
            "/auth/register",
            json={
                "full_name": "Morgan Caregiver",
                "email": "morgan@example.test",
                "password": "MorganPass123",
                "role": "caregiver",
                "date_of_birth": "1988-03-02",
                "patient_name": "Riley Patient",
                "patient_date_of_birth": "2018-11-14",
                "caregiver_relationship": "Parent",
            },
        )
        self.assertEqual(registered.status_code, 201, registered.text)
        self.assertEqual(registered.json()["patient_name"], "Riley Patient")
        self.assertEqual(registered.json()["patient_date_of_birth"], "2018-11-14")
        current_user = self.client.get("/auth/me")
        self.assertEqual(current_user.status_code, 200, current_user.text)
        self.assertEqual(current_user.json()["full_name"], "Morgan Caregiver")
        self.assertEqual(current_user.json()["patient_name"], "Riley Patient")
        self.assertEqual(current_user.json()["caregiver_relationship"], "Parent")

    def test_registration_rejects_future_date_of_birth(self):
        response = self.client.post(
            "/auth/register",
            json={
                "full_name": "Future Patient",
                "email": "future@example.test",
                "password": "FuturePass123",
                "date_of_birth": "2999-01-01",
            },
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()

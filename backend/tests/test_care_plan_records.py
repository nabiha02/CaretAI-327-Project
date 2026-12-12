"""Isolated regression tests for account-owned care plans and files."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from app.main import app

PNG = b"\x89PNG\r\n\x1a\nsynthetic test image"


class CarePlanRecordsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = os.environ.get("CARETAI_DB_PATH")
        self.db = str(Path(self.temp.name) / "test.sqlite3")
        os.environ["CARETAI_DB_PATH"] = self.db
        self.a = TestClient(app)
        self.b = TestClient(app)
        self.creds = {"full_name": "Synthetic Patient A", "email": "synthetic-a@example.test", "password": "TestingPass123", "role": "patient"}
        a = self.a.post("/auth/register", json=self.creds)
        self.assertEqual(a.status_code, 201, a.text)
        self.a_id = a.json()["id"]
        b = self.b.post("/auth/register", json={**self.creds, "full_name": "Synthetic Patient B", "email": "synthetic-b@example.test"})
        self.assertEqual(b.status_code, 201, b.text)

    def tearDown(self):
        self.a.close()
        self.b.close()
        if self.old_db is None:
            os.environ.pop("CARETAI_DB_PATH", None)
        else:
            os.environ["CARETAI_DB_PATH"] = self.old_db
        self.temp.cleanup()

    def upload(self, data=PNG, **kw):
        return self.a.post("/api/uploads", data={"kind": "test_report", "patient": "spoofed"},
                           files={"file": ("synthetic.png", data, "image/png")}, **kw)

    def test_upload_logout_login_persistence_and_isolation(self):
        self.assertEqual(self.a.get("/api/care-plan").status_code, 404)
        self.assertEqual(self.a.get("/api/uploads").json(), [])
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.text)
        file_id = response.json()["id"]
        self.assertEqual(self.a.get("/api/uploads").json()[0]["id"], file_id)
        self.assertEqual(self.b.get("/api/uploads").json(), [])
        self.assertEqual(self.b.get(f"/api/uploads/{file_id}/file").status_code, 404)
        self.assertEqual(self.b.delete(f"/api/uploads/{file_id}").status_code, 404)
        got = self.a.get(f"/api/uploads/{file_id}/file?inline=true")
        self.assertEqual(got.content, PNG)
        self.assertEqual(got.headers["cache-control"], "private, no-store")
        self.a.post("/auth/logout")
        self.assertEqual(self.a.get("/api/uploads").status_code, 401)
        self.assertEqual(self.a.get(f"/api/uploads/{file_id}/file").status_code, 401)
        login = self.a.post("/auth/login", json={"email": self.creds["email"], "password": self.creds["password"]})
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(self.a.get("/api/uploads").json()[0]["id"], file_id)
        self.assertEqual(self.a.get(f"/api/uploads/{file_id}/file").content, PNG)
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT owner_id FROM patient_uploads WHERE id=?", (file_id,)).fetchone()[0], self.a_id)
        self.assertEqual(self.a.delete(f"/api/uploads/{file_id}").status_code, 204)
        self.assertEqual(self.a.get(f"/api/uploads/{file_id}/file").status_code, 404)

    def test_validation_and_cross_origin_write(self):
        self.assertEqual(self.upload(b"").status_code, 400)
        self.assertEqual(self.upload(b"not an image").status_code, 400)
        self.assertEqual(self.upload(PNG + b"x" * (10 * 1024 * 1024)).status_code, 413)
        self.assertEqual(self.upload(headers={"origin": "https://attacker.example"}).status_code, 403)
        pdf = self.a.post("/api/uploads", data={"kind": "prescription"}, files={"file": ("test.pdf", b"%PDF-1.4\nsynthetic", "application/pdf")})
        self.assertEqual(pdf.status_code, 201, pdf.text)
        read = self.a.get(f"/api/uploads/{pdf.json()['id']}/file?inline=true")
        self.assertTrue(read.headers["content-disposition"].startswith("attachment"))

    def test_care_plan_is_scoped_to_owner(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute("INSERT INTO patient_care_plans (id,owner_id,plan_json,created_at) VALUES (?,?,?,?)",
                         (str(uuid4()), self.a_id, json.dumps({"notes": "synthetic"}), "2026-12-12"))
        self.assertEqual(self.a.get("/api/care-plan").json()["notes"], "synthetic")
        self.assertEqual(self.b.get("/api/care-plan").status_code, 404)

    def test_doctor_cannot_read_patient_records(self):
        doctor = TestClient(app)
        try:
            response = doctor.post("/auth/register", json={**self.creds, "email": "doctor@example.test", "role": "doctor"})
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(doctor.get("/api/uploads").status_code, 403)
            self.assertEqual(doctor.get("/api/care-plan").status_code, 403)
        finally:
            doctor.close()

"""Local admin tests use isolated synthetic SQLite databases only."""
from contextlib import closing
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app
from app.admin_setup import main as setup_main
from app.database.client import database_connection

class AdminTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "demo.sqlite3"
        self.previous = os.environ.get("CARETAI_DB_PATH")
        with patch("sys.argv", ["admin_setup", "seed-demo", "--db", str(self.path)]), \
             patch("builtins.input", side_effect=["Local Admin", "admin@example.test"]), \
             patch("app.admin_setup.getpass", side_effect=["AdminPass123", "AdminPass123"]):
            setup_main()
        os.environ["CARETAI_DB_PATH"] = str(self.path)
        self.admin = TestClient(app)
        self.visitor = TestClient(app)
        response = self.admin.post("/auth/login", json={"email": "admin@example.test", "password": "AdminPass123"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["role"], "admin")

    def tearDown(self):
        self.admin.close(); self.visitor.close()
        if self.previous is None: os.environ.pop("CARETAI_DB_PATH", None)
        else: os.environ["CARETAI_DB_PATH"] = self.previous
        self.tmp.cleanup()

    def test_seed_migration_and_refusal(self):
        with database_connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM schema_migrations WHERE version=1").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 4)
        with database_connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 4)
        self.assertEqual(self.admin.get("/admin/dashboard").json(), {"doctors": 1, "patients": 1, "caregivers": 1, "active": 3, "audit_events": 0})
        with patch("sys.argv", ["admin_setup", "seed-demo", "--db", str(self.path)]), self.assertRaises(SystemExit): setup_main()

    def test_anonymous_and_non_admin_roles_forbidden(self):
        paths = [("get", "/admin/dashboard"), ("get", "/admin/accounts"), ("get", "/admin/audit-logs"), ("post", "/admin/accounts"), ("patch", "/admin/accounts/anything")]
        for method, path in paths:
            response = getattr(self.visitor, method)(path, **({"json": {}} if method != "get" else {}))
            self.assertEqual(response.status_code, 401, path)
        for role in ("patient", "caregiver", "doctor"):
            client = TestClient(app)
            response = client.post("/auth/register", json={"full_name": "Test User", "email": f"{role}@example.test", "password": "Pass12345", "role": role})
            self.assertEqual(response.status_code, 201, response.text)
            for method, path in paths:
                response = getattr(client, method)(path, **({"json": {}} if method != "get" else {}))
                self.assertEqual(response.status_code, 403, f"{role} {path}")
            client.close()
        self.assertEqual(self.visitor.post("/auth/register", json={"full_name": "Evil", "email": "evil@example.test", "password": "Pass12345", "role": "admin"}).status_code, 422)
        self.assertEqual(self.visitor.get("/admin/accounts", headers={"X-Role": "admin"}).status_code, 401)

    def test_changes_session_revocation_and_audit(self):
        payload = {"full_name": "Taylor Test", "email": "taylor@example.test", "password": "InitialPass123", "role": "patient"}
        created = self.admin.post("/admin/accounts", json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        target = created.json()["id"]
        self.assertEqual(self.admin.post("/admin/accounts", json=payload).status_code, 409)
        patient = TestClient(app)
        self.assertEqual(patient.post("/auth/login", json={"email": payload["email"], "password": payload["password"]}).status_code, 200)
        self.assertEqual(self.admin.patch(f"/admin/accounts/{target}", json={"full_name": "Taylor Updated", "is_active": False}).status_code, 200)
        self.assertEqual(patient.get("/auth/me").status_code, 401)
        self.assertEqual(patient.post("/auth/login", json={"email": payload["email"], "password": payload["password"]}).status_code, 401)
        self.assertEqual(self.admin.patch(f"/admin/accounts/{target}", json={"is_active": True}).status_code, 200)
        self.assertEqual(patient.post("/auth/login", json={"email": payload["email"], "password": payload["password"]}).status_code, 200)
        self.assertEqual(self.admin.patch(f"/admin/accounts/{target}", json={"role": "admin"}).status_code, 422)
        logs = self.admin.get("/admin/audit-logs").json()
        self.assertEqual(len(logs), 3)
        self.assertNotIn(payload["password"], str(logs)); self.assertNotIn(payload["email"], str(logs))
        self.assertTrue(all(x["target_id"] == target and x["actor_name"] == "Local Admin" for x in logs))
        self.assertEqual(self.admin.patch(f"/admin/accounts/{target}", json={"is_active": True}).status_code, 200)
        self.assertEqual(len(self.admin.get("/admin/audit-logs").json()), 3)
        patient.close()

    def test_admin_target_and_cross_origin_rejected(self):
        admin_id = self.admin.get("/auth/me").json()["id"]
        self.assertEqual(self.admin.patch(f"/admin/accounts/{admin_id}", json={"is_active": False}).status_code, 404)
        payload = {"full_name": "Cross Origin", "email": "cross@example.test", "password": "InitialPass123", "role": "doctor"}
        self.assertEqual(self.admin.post("/admin/accounts", json=payload, headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.admin.post("/admin/accounts", content="{}", headers={"Content-Type": "text/plain"}).status_code, 415)
        self.assertEqual(self.admin.get("/admin/dashboard").json()["audit_events"], 0)

    def test_failed_audit_rolls_back_mutation(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON admin_audit_log BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END")
            db.commit()
        payload = {"full_name": "Rollback", "email": "rollback@example.test", "password": "InitialPass123", "role": "doctor"}
        self.assertEqual(self.admin.post("/admin/accounts", json=payload).status_code, 500)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users WHERE email=?", (payload["email"],)).fetchone()[0], 0)

    def test_legacy_visit_survives_migration(self):
        old_path = Path(self.tmp.name) / "old.sqlite3"
        with closing(sqlite3.connect(old_path)) as db:
            db.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY, date TEXT NOT NULL, mode TEXT NOT NULL, language TEXT NOT NULL, status TEXT NOT NULL, mainConcern TEXT NOT NULL, onset TEXT NOT NULL, created_at TEXT NOT NULL)")
            db.execute("INSERT INTO visits (date,mode,language,status,mainConcern,onset,created_at) VALUES ('2020-01-01','Chat','English','In Progress','Fictional concern','Today','2020-01-01')")
            db.commit()
        os.environ["CARETAI_DB_PATH"] = str(old_path)
        with database_connection() as db:
            self.assertEqual(db.execute("SELECT mainConcern FROM visits").fetchone()[0], "Fictional concern")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM admin_grants").fetchone()[0], 0)
        os.environ["CARETAI_DB_PATH"] = str(self.path)

if __name__ == "__main__": unittest.main()

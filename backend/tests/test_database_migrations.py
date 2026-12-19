"""Fresh and legacy SQLite initialization using fictional records only."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

from app.database.client import database_connection
from app.services.storage import get_visit, insert_message, list_reports


TABLES = {"users", "auth_sessions", "doctor_patient_assignments", "visits", "messages", "reports", "visit_doctor_assignments"}


class DatabaseConfigurationTests(unittest.TestCase):
    def test_ambiguous_sqlite_path_never_connects_to_postgres(self):
        with patch.dict(os.environ, {"CARETAI_DB_BACKEND": "postgres", "CARETAI_DB_PATH": "isolated.sqlite3", "CARETAI_DATABASE_URL": "postgresql://example.invalid/db"}):
            with self.assertRaisesRegex(RuntimeError, "Unset CARETAI_DB_PATH"):
                with database_connection():
                    self.fail("Unexpected connection")

    def test_remote_postgres_requires_tls(self):
        with patch.dict(os.environ, {"CARETAI_DB_BACKEND": "postgres", "CARETAI_DB_PATH": "", "CARETAI_DATABASE_URL": "postgresql://example.invalid/db?sslmode=disable"}):
            with self.assertRaisesRegex(RuntimeError, "require TLS"):
                with database_connection():
                    self.fail("Unexpected connection")


class DatabaseMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "test.sqlite3"
        self.environment = patch.dict(os.environ, {"CARETAI_DB_PATH": str(self.path)})
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temp.cleanup()

    def table_names(self, connection):
        return {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )}

    def test_fresh_database_is_complete_and_idempotent(self):
        for _ in range(2):
            with database_connection() as connection:
                self.assertEqual(self.table_names(connection), TABLES)
                self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertEqual(
                    {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger'")},
                    {"validate_doctor_patient_assignment_insert", "validate_doctor_patient_assignment_update"},
                )

    def test_legacy_upgrade_preserves_records_and_adds_missing_tables(self):
        # A pre-auth demo with integer IDs and one existing report but no messages.
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.executescript("""
                CREATE TABLE visits (
                    id INTEGER PRIMARY KEY, date TEXT NOT NULL, mode TEXT NOT NULL,
                    language TEXT NOT NULL, status TEXT NOT NULL, duration TEXT,
                    mainConcern TEXT NOT NULL, onset TEXT NOT NULL, pattern TEXT,
                    reportedInformation TEXT NOT NULL, quotes TEXT NOT NULL,
                    summary TEXT NOT NULL, notMentioned TEXT NOT NULL, review TEXT NOT NULL,
                    recommendations TEXT, followup TEXT, created_at TEXT NOT NULL
                );
                CREATE TABLE reports (
                    id INTEGER PRIMARY KEY, visit_id INTEGER NOT NULL REFERENCES visits(id),
                    report_name TEXT NOT NULL, status TEXT NOT NULL, summary TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                INSERT INTO visits VALUES (7, '2026-01-01', 'Chat', 'English', 'Confirmed',
                    NULL, 'Fictional concern', 'Today', NULL, '[]', '[]', 'Fictional summary',
                    '[]', '{}', NULL, NULL, '2026-01-01');
                INSERT INTO reports VALUES (3, 7, 'Fictional report', 'Draft',
                    'Fictional summary', '2026-01-01', '2026-01-01');
            """)
        with database_connection() as connection:
            self.assertEqual(self.table_names(connection), TABLES)
            visit = connection.execute("SELECT * FROM visits WHERE id=7").fetchone()
            public_id = visit["public_id"]
            UUID(public_id)
            self.assertEqual(visit["mainConcern"], "Fictional concern")
            self.assertIsNone(visit["owner_id"])
            self.assertEqual(get_visit(connection, public_id)["summary"], "Fictional summary")
            reports = list_reports(connection, visit_id=public_id)
            self.assertEqual(len(reports), 1)
            self.assertEqual(reports[0]["report_name"], "Fictional report")
            UUID(reports[0]["id"])
            message = insert_message(connection, public_id, "Patient", "Fictional message")
            self.assertEqual(message["visit_id"], public_id)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        with database_connection() as connection:
            self.assertEqual(connection.execute("SELECT public_id FROM visits WHERE id=7").fetchone()[0], public_id)
            self.assertEqual(connection.execute("SELECT count(*) FROM messages").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT count(*) FROM reports").fetchone()[0], 1)

    def test_failed_upgrade_rolls_back_schema_and_preserves_rows(self):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL)")
            connection.execute("INSERT INTO visits VALUES (1, '2026-01-01')")
        with patch("app.database.client._ensure_public_ids", side_effect=RuntimeError("migration failed")):
            with self.assertRaisesRegex(RuntimeError, "migration failed"):
                with database_connection():
                    pass
        with closing(sqlite3.connect(self.path)) as connection:
            self.assertEqual(self.table_names(connection), {"visits"})
            self.assertEqual(connection.execute("SELECT * FROM visits").fetchall(), [(1, "2026-01-01")])
            self.assertEqual([row[1] for row in connection.execute("PRAGMA table_info(visits)")], ["id", "created_at"])

    def test_application_failure_rolls_back_writes_not_schema(self):
        with self.assertRaisesRegex(RuntimeError, "request failed"):
            with database_connection() as connection:
                connection.execute(
                    "INSERT INTO users (id, full_name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    ("fictional", "Fictional User", "fictional@example.test", "not-a-real-hash", "patient", "2026-01-01"),
                )
                raise RuntimeError("request failed")
        with database_connection() as connection:
            self.assertEqual(self.table_names(connection), TABLES)
            self.assertEqual(connection.execute("SELECT count(*) FROM users").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()

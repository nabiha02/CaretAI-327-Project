"""SQLite storage for the local CARETAI demo backend.

New local rows use UUID primary keys to match Supabase and the frontend. When
opening a legacy integer-key database, an additive public_id column preserves
its existing rows and relationships while presenting the same UUID API IDs.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
from typing import Iterator
from uuid import uuid4


DEFAULT_DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "caretai.sqlite3"


def _ensure_public_ids(connection: sqlite3.Connection, table: str) -> None:
    columns = {row["name"]: row for row in connection.execute(f'PRAGMA table_info("{table}")')}
    if "public_id" not in columns:
        # Fresh UUID-keyed tables already store the canonical ID in id.
        id_type = str(columns["id"]["type"]).upper()
        if id_type in {"TEXT", "UUID"}:
            return
        connection.execute(f'ALTER TABLE "{table}" ADD COLUMN public_id TEXT')
    rows = connection.execute(f'SELECT id FROM "{table}" WHERE public_id IS NULL').fetchall()
    for row in rows:
        connection.execute(
            f'UPDATE "{table}" SET public_id = ? WHERE id = ?',
            (str(uuid4()), row["id"]),
        )
    connection.execute(
        f'CREATE UNIQUE INDEX IF NOT EXISTS "{table}_public_id_idx" ON "{table}"(public_id)'
    )


def _ensure_column(connection: sqlite3.Connection, table: str, name: str, declaration: str) -> None:
    columns = {row["name"] for row in connection.execute(f'PRAGMA table_info("{table}")')}
    if name not in columns:
        connection.execute(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {declaration}')


@contextmanager
def database_connection() -> Iterator[sqlite3.Connection]:
    """Yield an initialized SQLite connection and always close it."""
    configured_path = os.getenv("CARETAI_DB_PATH", "").strip()
    database_path = Path(configured_path) if configured_path else DEFAULT_DATABASE_PATH
    if str(database_path) != ":memory:":
        database_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(str(database_path), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('patient', 'caregiver', 'doctor')),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS auth_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS auth_sessions_user_idx ON auth_sessions(user_id);
            CREATE TABLE IF NOT EXISTS visits (
                id TEXT PRIMARY KEY,
                owner_id TEXT REFERENCES users(id) ON DELETE SET NULL,
                date TEXT NOT NULL,
                mode TEXT NOT NULL,
                language TEXT NOT NULL,
                status TEXT NOT NULL,
                duration TEXT,
                "mainConcern" TEXT NOT NULL,
                onset TEXT NOT NULL,
                pattern TEXT,
                "reportedInformation" TEXT NOT NULL DEFAULT '[]',
                quotes TEXT NOT NULL DEFAULT '[]',
                summary TEXT NOT NULL DEFAULT '',
                "notMentioned" TEXT NOT NULL DEFAULT '[]',
                review TEXT NOT NULL DEFAULT '{}',
                recommendations TEXT,
                followup TEXT,
                intake_step INTEGER NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0,
                "askedQuestionIds" TEXT NOT NULL DEFAULT '[]',
                "coveredFactIds" TEXT NOT NULL DEFAULT '[]',
                "safetyEscalated" INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                visit_id TEXT NOT NULL REFERENCES visits(id) ON DELETE CASCADE,
                author TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS messages_visit_id_idx ON messages(visit_id, id);
            CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY,
                visit_id TEXT NOT NULL REFERENCES visits(id) ON DELETE CASCADE,
                report_name TEXT NOT NULL,
                status TEXT NOT NULL,
                summary TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS reports_visit_id_idx ON reports(visit_id, id);
            CREATE TABLE IF NOT EXISTS patient_care_plans (
                id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                plan_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS patient_care_plans_owner_idx
                ON patient_care_plans(owner_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS patient_uploads (
                id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK(kind IN ('prescription', 'test_report')),
                filename TEXT NOT NULL,
                content_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                data BLOB NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS patient_uploads_owner_idx
                ON patient_uploads(owner_id, created_at DESC);
            """
        )

        # Additive local upgrades preserve existing users and visit relationships.
        _ensure_column(connection, "users", "date_of_birth", "TEXT")
        _ensure_column(connection, "users", "patient_name", "TEXT")
        _ensure_column(connection, "users", "patient_date_of_birth", "TEXT")
        _ensure_column(connection, "users", "caregiver_relationship", "TEXT")
        _ensure_column(connection, "visits", "owner_id", "TEXT REFERENCES users(id) ON DELETE SET NULL")
        connection.execute("CREATE INDEX IF NOT EXISTS visits_owner_created_idx ON visits(owner_id, created_at)")
        _ensure_column(connection, "visits", "intake_step", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(connection, "visits", "completed", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(connection, "visits", "askedQuestionIds", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(connection, "visits", "coveredFactIds", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(connection, "visits", "safetyEscalated", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(connection, "visits", "follow_up_of", "TEXT")
        _ensure_public_ids(connection, "visits")
        _ensure_public_ids(connection, "messages")
        _ensure_public_ids(connection, "reports")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

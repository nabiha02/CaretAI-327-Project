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
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from dotenv import load_dotenv

# Load only the backend's local server-side environment; never overwrite process settings.
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)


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


class _PostgresConnection:
    """Small DB-API bridge for this application's parameterized SQLite-style SQL."""

    is_postgres = True

    def __init__(self, connection, integrity_error):
        self.connection = connection
        self.integrity_error = integrity_error

    def execute(self, sql, parameters=()):
        statement = sql.strip().upper()
        # SQLite's IMMEDIATE mode serializes the care-workspace read/modify/write
        # sequences. A transaction-scoped advisory lock provides the same guard
        # across all CARETAI Postgres instances.
        if statement in {"BEGIN", "BEGIN IMMEDIATE"}:
            if statement == "BEGIN IMMEDIATE":
                self.connection.execute("SELECT pg_advisory_xact_lock(433674581)")
            return None
        try:
            return self.connection.execute(sql.replace("?", "%s"), parameters)
        except self.integrity_error as exc:
            raise sqlite3.IntegrityError("Database constraint violation") from exc


@contextmanager
def database_connection() -> Iterator:
    """Use SQLite by default, or the explicitly configured shared Postgres store."""
    backend = os.getenv("CARETAI_DB_BACKEND", "sqlite").strip().lower()
    if backend == "postgres":
        # Existing isolated SQLite tests set this path. Never silently direct
        # those tests (or any ambiguous configuration) to a shared database.
        if os.getenv("CARETAI_DB_PATH", "").strip():
            raise RuntimeError("Unset CARETAI_DB_PATH when using Postgres")
        url = os.getenv("CARETAI_DATABASE_URL", "").strip()
        if not url or not url.startswith(("postgresql://", "postgres://")):
            raise RuntimeError("CARETAI_DATABASE_URL must be a PostgreSQL connection URL")
        parts = urlsplit(url)
        options = parse_qs(parts.query)
        sslmode = options.get("sslmode", ["require"])[-1]
        # Only a deliberately isolated local test server may disable TLS.
        local = parts.hostname in {"localhost", "127.0.0.1", "::1"} and not ({"host", "hostaddr"} & options.keys())
        if sslmode not in {"require", "verify-ca", "verify-full"} and not (local and sslmode == "disable"):
            raise RuntimeError("Postgres connections must require TLS")
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError("Install the backend requirements for Postgres support") from exc
        with psycopg.connect(url, sslmode=sslmode, row_factory=dict_row, prepare_threshold=None) as connection:
            # SET LOCAL also works with transaction poolers, without leaking session state.
            connection.execute("SET LOCAL search_path TO caretai")
            yield _PostgresConnection(connection, psycopg.IntegrityError)
        return
    if backend != "sqlite":
        raise RuntimeError("CARETAI_DB_BACKEND must be sqlite or postgres")
    configured_path = os.getenv("CARETAI_DB_PATH", "").strip()
    database_path = Path(configured_path) if configured_path else DEFAULT_DATABASE_PATH
    if str(database_path) != ":memory:":
        database_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(str(database_path), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        # executescript otherwise commits each schema change before later upgrades.
        # Keep all additive upgrades atomic, including legacy public-ID backfills.
        connection.executescript(
            """
            BEGIN IMMEDIATE;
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
            -- Access is provisioned explicitly; existing users are never assigned automatically.
            CREATE TABLE IF NOT EXISTS doctor_patient_assignments (
                doctor_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                patient_owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                assigned_at TEXT NOT NULL,
                PRIMARY KEY (doctor_id, patient_owner_id)
            );
            CREATE TRIGGER IF NOT EXISTS validate_doctor_patient_assignment_insert
            BEFORE INSERT ON doctor_patient_assignments
            WHEN NOT EXISTS (SELECT 1 FROM users WHERE id = NEW.doctor_id AND role = 'doctor')
              OR NOT EXISTS (SELECT 1 FROM users WHERE id = NEW.patient_owner_id AND role IN ('patient', 'caregiver'))
            BEGIN SELECT RAISE(ABORT, 'Invalid doctor-patient assignment'); END;
            CREATE TRIGGER IF NOT EXISTS validate_doctor_patient_assignment_update
            BEFORE UPDATE OF doctor_id, patient_owner_id ON doctor_patient_assignments
            WHEN NOT EXISTS (SELECT 1 FROM users WHERE id = NEW.doctor_id AND role = 'doctor')
              OR NOT EXISTS (SELECT 1 FROM users WHERE id = NEW.patient_owner_id AND role IN ('patient', 'caregiver'))
            BEGIN SELECT RAISE(ABORT, 'Invalid doctor-patient assignment'); END;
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
            -- One chosen doctor per visit; unlike legacy owner assignments this
            -- does not grant access to the patient's other visits.
            CREATE TABLE IF NOT EXISTS visit_doctor_assignments (
                visit_id PRIMARY KEY REFERENCES visits(id) ON DELETE RESTRICT,
                doctor_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                selection_method TEXT NOT NULL CHECK (selection_method IN ('patient', 'caretai')),
                assigned_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS visit_doctor_assignments_doctor_idx
                ON visit_doctor_assignments(doctor_id, visit_id);
            """
        )
        # Additive administrator migration. Existing visit tables are unchanged.
        connection.execute("""CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY, full_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('patient','caregiver','doctor')),
            date_of_birth TEXT, patient_name TEXT, patient_date_of_birth TEXT,
            caregiver_relationship TEXT, created_at TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1
        )""")
        columns = {row['name'] for row in connection.execute('PRAGMA table_info(users)')}
        for name, declaration in (
            ('date_of_birth', 'TEXT'), ('patient_name', 'TEXT'), ('patient_date_of_birth', 'TEXT'),
            ('caregiver_relationship', 'TEXT'), ('is_active', 'INTEGER NOT NULL DEFAULT 1'),
        ):
            if name not in columns:
                connection.execute(f'ALTER TABLE users ADD COLUMN {name} {declaration}')
        connection.execute("""CREATE TABLE IF NOT EXISTS auth_sessions (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, expires_at TEXT NOT NULL
        )""")
        connection.execute("CREATE INDEX IF NOT EXISTS auth_sessions_user_idx ON auth_sessions(user_id)")
        connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        connection.execute("""CREATE TABLE IF NOT EXISTS admin_grants (
            user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, created_at TEXT NOT NULL
        )""")
        connection.execute("""CREATE TABLE IF NOT EXISTS admin_audit_log (
            id TEXT PRIMARY KEY, actor_id TEXT NOT NULL REFERENCES users(id), action TEXT NOT NULL,
            target_id TEXT NOT NULL REFERENCES users(id), details TEXT NOT NULL, created_at TEXT NOT NULL
        )""")
        connection.execute("CREATE INDEX IF NOT EXISTS admin_audit_created_idx ON admin_audit_log(created_at DESC)")
        connection.execute("INSERT OR IGNORE INTO schema_migrations VALUES (1, datetime('now'))")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

import os

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/caretai"
)

pool = ConnectionPool(
    DATABASE_URL,
    min_size=1,
    max_size=5,
    kwargs={"row_factory": dict_row},
    open=False,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS care_plans (
    id             BIGSERIAL PRIMARY KEY,
    patient_name   TEXT        NOT NULL,
    age            SMALLINT,
    notes          TEXT        NOT NULL DEFAULT '',
    follow_up_date DATE,
    updated_by     TEXT        NOT NULL DEFAULT 'Doctor',
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS care_plan_medicines (
    id           BIGSERIAL PRIMARY KEY,
    care_plan_id BIGINT   NOT NULL REFERENCES care_plans(id) ON DELETE CASCADE,
    position     SMALLINT NOT NULL,
    name         TEXT     NOT NULL,
    unit         TEXT     NOT NULL DEFAULT 'tablet' CHECK (unit IN ('tablet', 'capsule', 'spoon', 'ml', 'drop')),
    morning      REAL     NOT NULL,
    noon         REAL     NOT NULL,
    night        REAL     NOT NULL,
    meal         TEXT     NOT NULL CHECK (meal IN ('Before meal', 'After meal', 'Any time')),
    days         SMALLINT NOT NULL CHECK (days BETWEEN 1 AND 365)
);

CREATE TABLE IF NOT EXISTS care_plan_diet (
    id           BIGSERIAL PRIMARY KEY,
    care_plan_id BIGINT   NOT NULL REFERENCES care_plans(id) ON DELETE CASCADE,
    position     SMALLINT NOT NULL,
    name         TEXT     NOT NULL,
    note         TEXT     NOT NULL DEFAULT '',
    morning      REAL     NOT NULL,
    noon         REAL     NOT NULL,
    night        REAL     NOT NULL
);

CREATE TABLE IF NOT EXISTS care_plan_tests (
    id           BIGSERIAL PRIMARY KEY,
    care_plan_id BIGINT   NOT NULL REFERENCES care_plans(id) ON DELETE CASCADE,
    position     SMALLINT NOT NULL,
    name         TEXT     NOT NULL,
    note         TEXT     NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS patient_uploads (
    id           BIGSERIAL PRIMARY KEY,
    patient_name TEXT        NOT NULL,
    kind         TEXT        NOT NULL DEFAULT 'prescription' CHECK (kind IN ('prescription', 'test_report')),
    filename     TEXT        NOT NULL,
    content_type TEXT        NOT NULL,
    size_bytes   INTEGER     NOT NULL,
    data         BYTEA       NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE patient_uploads
    ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'prescription'
    CHECK (kind IN ('prescription', 'test_report'));

CREATE INDEX IF NOT EXISTS idx_care_plans_patient ON care_plans (lower(patient_name), id DESC);
CREATE INDEX IF NOT EXISTS idx_cp_medicines ON care_plan_medicines (care_plan_id);
CREATE INDEX IF NOT EXISTS idx_cp_diet ON care_plan_diet (care_plan_id);
CREATE INDEX IF NOT EXISTS idx_cp_tests ON care_plan_tests (care_plan_id);
CREATE INDEX IF NOT EXISTS idx_uploads_patient ON patient_uploads (lower(patient_name));
"""


def init_db() -> None:
    with pool.connection() as conn:
        conn.execute(SCHEMA)

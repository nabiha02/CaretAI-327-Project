-- Explicit, one-time installation for a NEW, dedicated CARETAI project.
-- This is independent of supabase/migrations/0001 and 0002, which model
-- different users, visits, authentication and policies. Never apply over data.
-- Intentionally fails if the schema already exists; no rows are migrated.
BEGIN;
CREATE SCHEMA caretai;
REVOKE ALL ON SCHEMA caretai FROM PUBLIC;
SET LOCAL search_path TO caretai;

CREATE TABLE users (
    id TEXT PRIMARY KEY, full_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('patient','caregiver','doctor')),
    date_of_birth TEXT, patient_name TEXT, patient_date_of_birth TEXT,
    caregiver_relationship TEXT, specialty TEXT, created_at TEXT NOT NULL
);
CREATE TABLE auth_sessions (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE INDEX auth_sessions_user_idx ON auth_sessions(user_id);
CREATE TABLE doctor_patient_assignments (
    doctor_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    patient_owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    assigned_at TEXT NOT NULL, PRIMARY KEY (doctor_id, patient_owner_id)
);
CREATE FUNCTION validate_doctor_patient_assignment() RETURNS trigger
LANGUAGE plpgsql SET search_path = caretai, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM users WHERE id = NEW.doctor_id AND role = 'doctor')
       OR NOT EXISTS (SELECT 1 FROM users WHERE id = NEW.patient_owner_id AND role IN ('patient','caregiver')) THEN
        RAISE EXCEPTION 'Invalid doctor-patient assignment' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER validate_doctor_patient_assignment BEFORE INSERT OR UPDATE OF doctor_id, patient_owner_id
    ON doctor_patient_assignments FOR EACH ROW EXECUTE FUNCTION validate_doctor_patient_assignment();
CREATE TABLE visits (
    id TEXT PRIMARY KEY, rowid BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
    owner_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    date TEXT NOT NULL, mode TEXT NOT NULL, language TEXT NOT NULL, status TEXT NOT NULL,
    duration TEXT, "mainConcern" TEXT NOT NULL, onset TEXT NOT NULL, pattern TEXT,
    "reportedInformation" TEXT NOT NULL DEFAULT '[]', quotes TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '', "notMentioned" TEXT NOT NULL DEFAULT '[]',
    review TEXT NOT NULL DEFAULT '{}', recommendations TEXT, followup TEXT,
    intake_step INTEGER NOT NULL DEFAULT 0, completed INTEGER NOT NULL DEFAULT 0,
    "askedQuestionIds" TEXT NOT NULL DEFAULT '[]', "coveredFactIds" TEXT NOT NULL DEFAULT '[]',
    "safetyEscalated" INTEGER NOT NULL DEFAULT 0, follow_up_of TEXT, created_at TEXT NOT NULL
);
CREATE INDEX visits_owner_created_idx ON visits(owner_id, created_at);
CREATE TABLE messages (
    id TEXT PRIMARY KEY, rowid BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
    visit_id TEXT NOT NULL REFERENCES visits(id) ON DELETE CASCADE,
    author TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX messages_visit_id_idx ON messages(visit_id, id);
CREATE TABLE reports (
    id TEXT PRIMARY KEY, rowid BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
    visit_id TEXT NOT NULL REFERENCES visits(id) ON DELETE CASCADE,
    report_name TEXT NOT NULL, status TEXT NOT NULL, summary TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX reports_visit_id_idx ON reports(visit_id, id);
CREATE TABLE visit_doctor_assignments (
    visit_id TEXT PRIMARY KEY REFERENCES visits(id) ON DELETE RESTRICT,
    doctor_id TEXT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    selection_method TEXT NOT NULL CHECK (selection_method IN ('patient','caretai')),
    assigned_at TEXT NOT NULL
);
CREATE INDEX visit_doctor_assignments_doctor_idx ON visit_doctor_assignments(doctor_id, visit_id);
CREATE TABLE visit_care_plans (
    visit_id TEXT PRIMARY KEY REFERENCES visits(id) ON DELETE RESTRICT,
    instructions TEXT NOT NULL, diet TEXT NOT NULL, medications TEXT NOT NULL,
    revision INTEGER NOT NULL, updated_by TEXT NOT NULL REFERENCES users(id), updated_at TEXT NOT NULL
);
CREATE TABLE visit_care_requests (
    id TEXT PRIMARY KEY, rowid BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
    visit_id TEXT NOT NULL REFERENCES visits(id) ON DELETE RESTRICT,
    doctor_id TEXT NOT NULL REFERENCES users(id), kind TEXT NOT NULL CHECK(kind IN ('test','report','comment')),
    title TEXT NOT NULL, instructions TEXT NOT NULL, created_at TEXT NOT NULL,
    response TEXT, responded_at TEXT
);
CREATE INDEX visit_care_requests_visit_idx ON visit_care_requests(visit_id, created_at);
CREATE TABLE visit_request_attachments (
    id TEXT PRIMARY KEY, rowid BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
    request_id TEXT NOT NULL REFERENCES visit_care_requests(id) ON DELETE RESTRICT,
    filename TEXT NOT NULL, content_type TEXT NOT NULL, content BYTEA NOT NULL,
    uploaded_by TEXT NOT NULL REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE INDEX visit_request_attachments_request_idx ON visit_request_attachments(request_id);
REVOKE ALL ON ALL TABLES IN SCHEMA caretai FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA caretai FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA caretai FROM PUBLIC;
-- Supabase roles are explicitly excluded even if default privileges are customized.
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON SCHEMA caretai FROM anon;
        REVOKE ALL ON ALL TABLES IN SCHEMA caretai FROM anon;
        REVOKE ALL ON ALL SEQUENCES IN SCHEMA caretai FROM anon;
        REVOKE ALL ON ALL FUNCTIONS IN SCHEMA caretai FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON SCHEMA caretai FROM authenticated;
        REVOKE ALL ON ALL TABLES IN SCHEMA caretai FROM authenticated;
        REVOKE ALL ON ALL SEQUENCES IN SCHEMA caretai FROM authenticated;
        REVOKE ALL ON ALL FUNCTIONS IN SCHEMA caretai FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        REVOKE ALL ON SCHEMA caretai FROM service_role;
        REVOKE ALL ON ALL TABLES IN SCHEMA caretai FROM service_role;
        REVOKE ALL ON ALL SEQUENCES IN SCHEMA caretai FROM service_role;
        REVOKE ALL ON ALL FUNCTIONS IN SCHEMA caretai FROM service_role;
    END IF;
END $$;
COMMIT;

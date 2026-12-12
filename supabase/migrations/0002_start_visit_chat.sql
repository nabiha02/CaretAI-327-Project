-- Additive schema and RLS changes for the existing chat-to-draft workflow.
-- Existing visits/messages/reports are retained. Apply only after 0001_initial_schema.sql.

ALTER TABLE public.visits
    ADD COLUMN IF NOT EXISTS "date" DATE,
    ADD COLUMN IF NOT EXISTS duration TEXT,
    ADD COLUMN IF NOT EXISTS "mainConcern" TEXT,
    ADD COLUMN IF NOT EXISTS onset TEXT,
    ADD COLUMN IF NOT EXISTS pattern TEXT,
    ADD COLUMN IF NOT EXISTS "reportedInformation" JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS quotes JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS "notMentioned" JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS review JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS recommendations JSONB,
    ADD COLUMN IF NOT EXISTS followup JSONB,
    ADD COLUMN IF NOT EXISTS intake_step INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS completed BOOLEAN NOT NULL DEFAULT FALSE;

UPDATE public.visits v
SET "date" = COALESCE(v."date", v.start_time::date, v.created_at::date, CURRENT_DATE),
    duration = COALESCE(v.duration, CASE WHEN v.duration_minutes IS NOT NULL
        THEN v.duration_minutes::text || ' minutes' END),
    "mainConcern" = COALESCE(v."mainConcern", (
        SELECT m.text FROM public.messages m
        WHERE m.visit_id = v.id AND m.author IN ('Patient', 'Caregiver')
        ORDER BY m.created_at, m.id LIMIT 1
    )),
    onset = COALESCE(v.onset, 'Not provided yet');

ALTER TABLE public.visits DROP CONSTRAINT IF EXISTS visits_status_check;
ALTER TABLE public.visits ADD CONSTRAINT visits_status_check
    CHECK (status IN ('In Progress', 'Confirmed', 'Reviewed', 'Cancelled')) NOT VALID;

-- Doctors only see visits explicitly assigned to them; assignment is server/admin managed.
CREATE TABLE IF NOT EXISTS public.visit_doctor_assignments (
    visit_id UUID NOT NULL REFERENCES public.visits(id) ON DELETE CASCADE,
    doctor_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    assigned_by UUID REFERENCES public.profiles(id),
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (visit_id, doctor_id)
);
CREATE INDEX IF NOT EXISTS idx_visit_doctor_assignments_doctor
    ON public.visit_doctor_assignments(doctor_id, visit_id);
ALTER TABLE public.visit_doctor_assignments ENABLE ROW LEVEL SECURITY;

-- SECURITY DEFINER prevents profile RLS from recursively querying itself for role checks.
CREATE OR REPLACE FUNCTION public.current_app_role()
RETURNS TEXT
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT role FROM public.profiles WHERE id = auth.uid() AND status = 'active'
$$;
REVOKE ALL ON FUNCTION public.current_app_role() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.current_app_role() TO authenticated, service_role;

DROP POLICY IF EXISTS "Admins view all profiles" ON public.profiles;
CREATE POLICY "Admins view all profiles" ON public.profiles
    FOR SELECT TO authenticated USING (public.current_app_role() = 'admin');

DROP POLICY IF EXISTS "Doctors view assigned visits" ON public.visits;
DROP POLICY IF EXISTS "Patients view own visits" ON public.visits;
DROP POLICY IF EXISTS "Admins view all visits" ON public.visits;
DROP POLICY IF EXISTS "Caregivers view approved visits" ON public.visits;
DROP POLICY IF EXISTS "Assigned doctors view visits" ON public.visits;
DROP POLICY IF EXISTS "Patients and approved caregivers start visits" ON public.visits;
DROP POLICY IF EXISTS "Patients and approved caregivers confirm visits" ON public.visits;
CREATE POLICY "Patients view own visits" ON public.visits
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'patient' AND patient_id = auth.uid()
    );
CREATE POLICY "Caregivers view approved visits" ON public.visits
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'caregiver' AND EXISTS (
            SELECT 1 FROM public.patient_caregivers pc
            WHERE pc.patient_id = visits.patient_id
              AND pc.caregiver_id = auth.uid() AND pc.status = 'approved'
        )
    );
CREATE POLICY "Assigned doctors view visits" ON public.visits
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'doctor' AND EXISTS (
            SELECT 1 FROM public.visit_doctor_assignments a
            WHERE a.visit_id = visits.id AND a.doctor_id = auth.uid()
        )
    );
CREATE POLICY "Admins view all visits" ON public.visits
    FOR SELECT TO authenticated USING (public.current_app_role() = 'admin');
CREATE POLICY "Patients and approved caregivers start visits" ON public.visits
    FOR INSERT TO authenticated WITH CHECK (
        (public.current_app_role() = 'patient' AND patient_id = auth.uid())
        OR (public.current_app_role() = 'caregiver' AND EXISTS (
            SELECT 1 FROM public.patient_caregivers pc
            WHERE pc.patient_id = visits.patient_id
              AND pc.caregiver_id = auth.uid() AND pc.status = 'approved'
        ))
    );
CREATE POLICY "Patients and approved caregivers confirm visits" ON public.visits
    FOR UPDATE TO authenticated
    USING (
        status IN ('In Progress', 'Confirmed') AND (
            (public.current_app_role() = 'patient' AND patient_id = auth.uid())
            OR (public.current_app_role() = 'caregiver' AND EXISTS (
                SELECT 1 FROM public.patient_caregivers pc
                WHERE pc.patient_id = visits.patient_id
                  AND pc.caregiver_id = auth.uid() AND pc.status = 'approved'
            ))
        )
    )
    WITH CHECK (
        status = 'Confirmed' AND review ->> 'patientConfirmed' = 'true' AND (
            (public.current_app_role() = 'patient' AND patient_id = auth.uid())
            OR (public.current_app_role() = 'caregiver' AND EXISTS (
                SELECT 1 FROM public.patient_caregivers pc
                WHERE pc.patient_id = visits.patient_id
                  AND pc.caregiver_id = auth.uid() AND pc.status = 'approved'
            ))
        )
    );
REVOKE UPDATE ON public.visits FROM anon, authenticated;
GRANT UPDATE (status, review) ON public.visits TO authenticated;
GRANT SELECT, INSERT ON public.visits TO authenticated;

DROP POLICY IF EXISTS "Patients view messages own visits" ON public.messages;
DROP POLICY IF EXISTS "Caregivers view messages own visits" ON public.messages;
DROP POLICY IF EXISTS "Doctors view assigned messages" ON public.messages;
DROP POLICY IF EXISTS "System messages CARETAI" ON public.messages;
DROP POLICY IF EXISTS "Patients send own visit messages" ON public.messages;
DROP POLICY IF EXISTS "Approved caregivers send visit messages" ON public.messages;
DROP POLICY IF EXISTS "Assigned doctors view messages" ON public.messages;
DROP POLICY IF EXISTS "Admins view all messages" ON public.messages;
CREATE POLICY "Patients view messages own visits" ON public.messages
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'patient' AND EXISTS (
            SELECT 1 FROM public.visits v
            WHERE v.id = messages.visit_id AND v.patient_id = auth.uid()
        )
    );
CREATE POLICY "Approved caregivers view messages" ON public.messages
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'caregiver' AND EXISTS (
            SELECT 1 FROM public.visits v
            JOIN public.patient_caregivers pc ON pc.patient_id = v.patient_id
            WHERE v.id = messages.visit_id AND pc.caregiver_id = auth.uid()
              AND pc.status = 'approved'
        )
    );
CREATE POLICY "Assigned doctors view messages" ON public.messages
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'doctor' AND EXISTS (
            SELECT 1 FROM public.visit_doctor_assignments a
            WHERE a.visit_id = messages.visit_id AND a.doctor_id = auth.uid()
        )
    );
CREATE POLICY "Admins view all messages" ON public.messages
    FOR SELECT TO authenticated USING (public.current_app_role() = 'admin');
CREATE POLICY "Patients send own visit messages" ON public.messages
    FOR INSERT TO authenticated WITH CHECK (
        public.current_app_role() = 'patient' AND author = 'Patient' AND EXISTS (
            SELECT 1 FROM public.visits v
            WHERE v.id = messages.visit_id AND v.patient_id = auth.uid()
        )
    );
CREATE POLICY "Approved caregivers send visit messages" ON public.messages
    FOR INSERT TO authenticated WITH CHECK (
        public.current_app_role() = 'caregiver' AND author = 'Caregiver' AND EXISTS (
            SELECT 1 FROM public.visits v
            JOIN public.patient_caregivers pc ON pc.patient_id = v.patient_id
            WHERE v.id = messages.visit_id AND pc.caregiver_id = auth.uid()
              AND pc.status = 'approved'
        )
    );
GRANT SELECT, INSERT (visit_id, author, text) ON public.messages TO authenticated;

DROP POLICY IF EXISTS "Patients view own reports" ON public.reports;
DROP POLICY IF EXISTS "Doctors view assigned reports" ON public.reports;
DROP POLICY IF EXISTS "Admins view all reports" ON public.reports;
DROP POLICY IF EXISTS "Caregivers view approved reports" ON public.reports;
DROP POLICY IF EXISTS "Assigned doctors view reports" ON public.reports;
CREATE POLICY "Patients view own reports" ON public.reports
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'patient' AND EXISTS (
            SELECT 1 FROM public.visits v
            WHERE v.id = reports.visit_id AND v.patient_id = auth.uid()
        )
    );
CREATE POLICY "Caregivers view approved reports" ON public.reports
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'caregiver' AND EXISTS (
            SELECT 1 FROM public.visits v
            JOIN public.patient_caregivers pc ON pc.patient_id = v.patient_id
            WHERE v.id = reports.visit_id AND pc.caregiver_id = auth.uid()
              AND pc.status = 'approved'
        )
    );
CREATE POLICY "Assigned doctors view reports" ON public.reports
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'doctor' AND EXISTS (
            SELECT 1 FROM public.visit_doctor_assignments a
            WHERE a.visit_id = reports.visit_id AND a.doctor_id = auth.uid()
        )
    );
CREATE POLICY "Admins view all reports" ON public.reports
    FOR SELECT TO authenticated USING (public.current_app_role() = 'admin');
GRANT SELECT ON public.reports TO authenticated;
REVOKE INSERT, UPDATE, DELETE ON public.reports FROM anon, authenticated;

DROP POLICY IF EXISTS "Patients view visit reviews" ON public.visit_reviews;
DROP POLICY IF EXISTS "Doctors view assigned reviews" ON public.visit_reviews;
DROP POLICY IF EXISTS "Admins view all reviews" ON public.visit_reviews;
CREATE POLICY "Patients view visit reviews" ON public.visit_reviews
    FOR SELECT TO authenticated USING (
        (public.current_app_role() = 'patient' AND EXISTS (
            SELECT 1 FROM public.visits v
            WHERE v.id = visit_reviews.visit_id AND v.patient_id = auth.uid()
        ))
        OR (public.current_app_role() = 'caregiver' AND EXISTS (
            SELECT 1 FROM public.visits v
            JOIN public.patient_caregivers pc ON pc.patient_id = v.patient_id
            WHERE v.id = visit_reviews.visit_id AND pc.caregiver_id = auth.uid()
              AND pc.status = 'approved'
        ))
    );
CREATE POLICY "Doctors view assigned reviews" ON public.visit_reviews
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'doctor' AND EXISTS (
            SELECT 1 FROM public.visit_doctor_assignments a
            WHERE a.visit_id = visit_reviews.visit_id AND a.doctor_id = auth.uid()
        )
    );
CREATE POLICY "Admins view all reviews" ON public.visit_reviews
    FOR SELECT TO authenticated USING (public.current_app_role() = 'admin');

DROP POLICY IF EXISTS "Users view own confirmations" ON public.report_confirmations;
DROP POLICY IF EXISTS "Admins view all confirmations" ON public.report_confirmations;
CREATE POLICY "Users view own confirmations" ON public.report_confirmations
    FOR SELECT TO authenticated USING (user_id = auth.uid());
CREATE POLICY "Admins view all confirmations" ON public.report_confirmations
    FOR SELECT TO authenticated USING (public.current_app_role() = 'admin');

DROP POLICY IF EXISTS "Doctors view own assignment rows" ON public.visit_doctor_assignments;
DROP POLICY IF EXISTS "Admins manage visit assignments" ON public.visit_doctor_assignments;
CREATE POLICY "Doctors view own assignment rows" ON public.visit_doctor_assignments
    FOR SELECT TO authenticated USING (
        public.current_app_role() = 'doctor' AND doctor_id = auth.uid()
    );
CREATE POLICY "Admins manage visit assignments" ON public.visit_doctor_assignments
    FOR ALL TO authenticated
    USING (public.current_app_role() = 'admin')
    WITH CHECK (
        public.current_app_role() = 'admin' AND EXISTS (
            SELECT 1 FROM public.profiles p
            WHERE p.id = visit_doctor_assignments.doctor_id
              AND p.role = 'doctor' AND p.status = 'active'
        )
    );
GRANT SELECT ON public.visit_doctor_assignments TO authenticated;
GRANT INSERT, UPDATE, DELETE ON public.visit_doctor_assignments TO authenticated;

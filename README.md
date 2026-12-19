# CARETAI

## Local merged version

This copy integrates the care-plan page and records into the patient portal. Care plans and uploaded records are stored in this copy's SQLite database and scoped to the signed-in patient/caregiver account; the original PostgreSQL care-plan source is preserved in `backend/care_plan_original/`. Existing data from other installations is not imported. This is a local prototype, not a production medical system: don't use real patient data.

From `backend/`, install `requirements.txt` into a Python virtual environment and run `CARETAI_FRONTEND_ORIGINS=http://127.0.0.1:18443 python -m uvicorn app.main:app --host 127.0.0.1 --port 18000`. From `frontend/`, run `npm ci`, then `VITE_API_BASE_URL=http://127.0.0.1:18000 npm run dev -- --host 127.0.0.1 --port 18443`. Open http://127.0.0.1:18443 and register or sign in. Records can be uploaded without a care plan.

The doctor-side plan authoring workflow is not implemented. A local operator can import an existing, validated JSON plan for a registered account using `python import_care_plan.py ACCOUNT_EMAIL path/to/plan.json` from `backend/`. This is an operator command, not doctor authentication. The original sample file is available in `backend/care_plan_original/`; it is not loaded automatically. The original docs below describe the base project and may mention its original ports and static care-plan screen.

## Clinical Analysis for Responsive Evaluation & Tracking using AI

CARETAI is a healthcare demo application designed to help patients, caregivers, and doctors collect and organize care information in a structured way. The experience guides conversations, turns patient-reported details into organized visit information, and presents that information for clinician review. It does not independently diagnose conditions, prescribe medication, or replace clinical judgment. The AI component in this project is used to collect and organize information for doctor review; the final diagnosis, treatment decision, and prescribing authority remain with the doctor.

## 1. Project overview

CARETAI combines a React + TypeScript + Vite frontend with a FastAPI backend using local SQLite by default or an explicitly configured shared Postgres database to demonstrate how patient and caregiver information can be gathered, structured, and reviewed in a healthcare context. It remains a prototype and demo, not a production medical system.

Intended users:
- Patients and caregivers recording symptoms or concerns
- Doctors reviewing organized patient visit information
- Admin users reviewing demo verification workflows

Important: this app is not a medical diagnostic tool and does not independently diagnose or prescribe medication.

## 2. Current project structure

### Root repository
The repository root contains the Git workspace and project configuration, including:
- `README.md` — project documentation
- `.gitignore` — ignore rules for `node_modules`, build output, logs, and temp files
- `.mise.toml` — toolchain configuration for Node.js and pnpm
- `.gitattributes` — Git attributes settings
- `AGENTS.md` — local project guidance and development notes

This repository is a Git project. Run frontend commands from `frontend/` and backend commands from `backend/`, rather than the repository root.

### `frontend/`
`frontend/` is the active application directory. It contains the React, TypeScript, and Vite app along with project dependencies and build configuration.

Key files include:
- `frontend/package.json` — scripts and dependencies
- `frontend/package-lock.json` — npm lockfile currently committed to the repo
- `frontend/vite.config.ts` — Vite dev server and build config
- `frontend/tsconfig.json` — TypeScript config
- `frontend/index.html` — app entry shell
- `frontend/src/` — frontend source code

### `frontend/src/`
The source code is organized by feature area:
- `frontend/src/app/` — application router and top-level app shell
- `frontend/src/auth/` — sign-in, sign-up, registration, and doctor verification screens
- `frontend/src/patient/` — patient/caregiver screens and related data
- `frontend/src/doctor/` — doctor dashboards and review workflows
- `frontend/src/admin/` — admin access and doctor-verification demo flows
- `frontend/src/landing/` — public landing page and marketing content
- `frontend/src/assets/` — frontend assets used by the app
- `frontend/src/index.css` — global styling entrypoint
- `frontend/src/main.tsx` — React application entry point

### `frontend/public/`
There is no `frontend/public/` directory in the current repository. The app does not currently rely on a checked-in static public-asset folder. The app shell is handled by `frontend/index.html`, and frontend assets are stored under `frontend/src/assets/`.

### `frontend/dist/`
`frontend/dist/` is the generated production build output directory. It is created when the Vite production build runs and is ignored by Git according to the repository `.gitignore`.

### `backend/`
`backend/` contains the FastAPI service, authentication, request/response schemas, clinical intake pipeline, CraftX adapter, and persistence layer. SQLite remains the default at `backend/data/caretai.sqlite3` (ignored by Git); `CARETAI_DB_PATH` selects a different SQLite file. A separate backend-only Postgres schema supports a shared Supabase database as described below. The backend uses its own account sessions, not Supabase Auth.

## 3. Prerequisites

Required tools:
- Node.js (includes `npm`)
- Git
- Python (for the FastAPI backend)
- VS Code (recommended editor)

Supported Node.js version:
- The repository currently pins Node.js 22 in `.mise.toml`.
- Vite 8 is used in `frontend/package.json`, and Node 22 is the current project baseline for this repo.

Verify installations:
```powershell
node --version
npm.cmd --version
git --version
```

Windows PowerShell note:
- Use `npm.cmd` in PowerShell when needed.
- Run frontend commands from `frontend/` and backend commands from `backend/`.

## 4. Installation

For frontend installation, run commands from the `frontend` directory, not from the repository root. Backend installation is documented in section 8.

```powershell
cd E:\Desktop\CaretAI\frontend
npm.cmd install
```

This installs the frontend dependencies declared in `frontend/package.json`.

Current package-manager status:
- The repo includes `frontend/package-lock.json`, so the current lockfile is npm-based.
- `.mise.toml` lists `pnpm`, but there is no `frontend/pnpm-lock.yaml` in the repository.
- Because the lockfile and package manager are inconsistent, the safest documented approach is to use npm for this repo until the toolchain is reconciled.

If you want the most reproducible install using the committed lockfile, use:
```powershell
cd E:\Desktop\CaretAI\frontend
npm.cmd ci
```

## 5. Run the development server

From the `frontend` directory:

```powershell
cd E:\Desktop\CaretAI\frontend
npm.cmd run dev
```

Vite prints the local URL in the terminal. Open the exact URL shown by Vite in your browser. The app is configured to host on `0.0.0.0` and use port `8443` in `frontend/vite.config.ts`, so the expected local dev URL is `http://localhost:8443` unless the port is changed by environment configuration.

Leave the terminal open while the development server is running. Use `Ctrl+C` to stop it.

## 6. Build and verify

Available scripts in `frontend/package.json`:
- `npm.cmd run dev` — starts the Vite development server
- `npm.cmd run build` — creates a production build
- `npm.cmd run preview` — serves the built app locally
- `npm.cmd run format` — runs the project formatter (`oxfmt`)

There is no dedicated TypeScript-check script in `package.json`. To run a TypeScript check manually:
```powershell
cd E:\Desktop\CaretAI\frontend
npx tsc --noEmit
```

Production build:
```powershell
cd E:\Desktop\CaretAI\frontend
npm.cmd run build
```

This generates the production output under `frontend/dist/`.

Local production preview:
```powershell
cd E:\Desktop\CaretAI\frontend
npm.cmd run preview
```

## 7. Troubleshooting

1. `ENOENT` for `package.json`
   - You are likely in the repository root instead of `frontend/`.
   - Fix:
     ```powershell
     cd E:\Desktop\CaretAI\frontend
     ```

2. `'vite' is not recognized`
   - The frontend dependencies were not installed, or the install was run from the wrong folder.
   - Fix:
     ```powershell
     cd E:\Desktop\CaretAI\frontend
     npm.cmd install
     ```
   - Confirm `frontend/node_modules/` exists before retrying.

3. Port already in use
   - Use the URL printed by Vite instead of assuming the default port.
   - The dev server uses port `8443` by default and `strictPort: true`; if it is occupied, free the port or set `PORT` before starting the server.

4. PowerShell npm execution-policy problems
   - Use `npm.cmd` instead of `npm`.
   - Example:
     ```powershell
     npm.cmd --version
     npm.cmd install
     npm.cmd run dev
     ```

5. Vite configuration warnings
   - Nonfatal warnings are different from actual startup failures.
   - If the app does not start, read the terminal error, confirm dependencies are installed, and check whether the port is already in use.

Do not reinstall Node.js or npm as the first troubleshooting step.

## 8. Local backend and AI status

The frontend connects to the FastAPI API for account sessions and patient visit, conversation, confirmation, and report workflows. Other screens and workflows still contain demo or static data. The API defaults to `http://<browser-hostname>:8000`; set frontend `VITE_API_BASE_URL` if a different API address is needed. The backend allows `http://localhost:8443` and `http://127.0.0.1:8443` by default; `CARETAI_FRONTEND_ORIGINS` accepts a comma-separated list of allowed origins.

For a local backend, from PowerShell:

```powershell
cd E:\Desktop\CaretAI\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Reuse the existing `.venv` if already set up. Open `http://localhost:8000/docs` to inspect the API. Register or sign in using `/auth/register` or `/auth/login` before calling protected endpoints; `/auth/me` and `/auth/logout` manage the current session. `POST /conversations` starts an intake with `main_concern`, optional `mode`, `language`, and `reporter`; send answers to `POST /conversations/{visit_id}/messages`. Completing the guided questions saves a `Draft` report; `POST /conversations/{visit_id}/draft-report` can also save an incomplete draft. `GET /conversations/{visit_id}` returns the visit, transcript, and progress; `POST /visits/{visit_id}/confirm` saves patient review corrections and refreshes the draft. The `/visits`, `/messages`, and `/reports` routes use the same configured store.

The backend uses password hashes and database-backed HttpOnly cookie sessions, and scopes visit access by owner. These are prototype controls, not a claim of production security or complete doctor access. Do not use real patient information for demo or test runs. The default SQLite database may contain existing records: use `CARETAI_DB_PATH` for an isolated test database. Opening SQLite through the application can initialize or alter its schema; never point tests or migrations at production records.

### Shared Supabase Postgres setup

This is a prototype for trusted groupmates, not production healthcare storage. Each groupmate runs their own backend, configured for the **same** database; accounts, sessions, visits, conversations, reports, care plans and attachments then persist in that database. Normal account and doctor-assignment access checks still apply; sharing a database does not automatically make one patient's visits visible to every account.

1. Choose a **new, dedicated, empty** Supabase project for the team. Do not run this setup on a project containing records. In its SQL Editor, run `backend/supabase_caretai.sql` once. It creates the private `caretai` schema and fails if that schema already exists; it does not import or modify SQLite records. Do not run `supabase/migrations/0001_initial_schema.sql` or `0002_start_visit_chat.sql` for this backend: they use an incompatible Supabase Auth/profiles model. Existing Supabase schemas and data require a separately planned migration, not this script.
2. Each groupmate installs the backend requirements (`pip install -r requirements.txt`); `psycopg[binary]` is needed for direct Postgres connections. Obtain the project's Postgres connection URI from Supabase's Connect dialog (the session pooler is useful on IPv4 networks). This is a **database** URI, not the project URL, anon key or service-role API key. Percent-encode special characters in the database password. Use TLS, preferably `sslmode=verify-full` with the appropriate trusted CA; at minimum use `sslmode=require`.
3. On each machine, add the following to the existing ignored `backend/.env`, replacing the placeholder locally with the same project's secret URI. Do not put it in the frontend, source control, chat, screenshots, or logs; share credentials only through an approved secure channel. Process environment variables take precedence over `.env`.

   ```dotenv
   CARETAI_DB_BACKEND=postgres
   CARETAI_DATABASE_URL=postgresql://USER:PASSWORD@HOST:PORT/DATABASE?sslmode=require
   ```

4. Unset/remove `CARETAI_DB_PATH` when using Postgres; the backend rejects the ambiguous combination. Restart each FastAPI server, register or sign in, and verify with **fictional** data from two machines. To return to the unchanged local database, set `CARETAI_DB_BACKEND=sqlite` or remove it and restart; SQLite records are not copied automatically.

> The database credential can read and change the shared database directly and bypasses application authorization; all holders must be trusted. The private schema is not intended for direct Supabase Data API access, and this backend does not use Supabase RLS or Supabase Auth for authorization. Do not expose the schema or credentials to browsers. HTTPS, secure cookies, access controls, backups and a security review are needed before handling real information.

The normal unittest suite must use SQLite even when `.env` selects Postgres. From `backend/` set `$env:CARETAI_DB_BACKEND='sqlite'` and `$env:CARETAI_AI_ENABLED='false'` before running `python -m unittest discover -s tests`. Optional Postgres tests require a **disposable localhost** database with `backend/supabase_caretai.sql` installed; set `CARETAI_TEST_POSTGRES_URL` to its local URI and run `python -m unittest discover -s tests -p test_postgres_shared.py`. They create fictional rows and refuse non-local hosts. Never use a shared, real, or production database for tests.

The backend can call CraftX for interview questions and report organization when `CRAFTX_API_KEY` is set and `CARETAI_AI_ENABLED` is not disabled. Optional `CRAFTX_API_URL` and `CRAFTX_MODEL` override provider defaults. Keep the key on the backend and out of Git and the frontend. Without a configured key, or when a provider response fails validation, the intake uses a controlled deterministic fallback. AI output requires clinical review and must not diagnose or prescribe.

## 9. Feature status

### Current demo flows and integrations
- Landing page and patient, caregiver, and doctor registration/sign-in screens use local backend accounts and cookie sessions.
- Patient visit listing, intake chat, transcript retrieval, confirmation, and draft saving call the local API. Structured facts include source references and statuses; unresolved details appear for review rather than being silently invented.
- The intake pipeline tracks question coverage, extracts facts, screens for urgent safety concerns, and can use CraftX with a deterministic fallback.
- Voice UI uses browser speech recognition and speech synthesis where supported; microphone access and browser support are required. Some follow-up and other UI flows still use demo data.
- Doctor and admin interfaces include demo content and verification states. Doctor accounts are currently redirected to the verification page instead of entering the doctor dashboard; this is not a completed clinician-review or verification workflow.
- SQLite stores users, sessions, visits, messages, and reports by default. An opt-in private Postgres schema supports a shared Supabase project after the team configures it; it is separate from the older Supabase Auth migrations.

These are prototype workflows, not secure production healthcare integrations. Production deployment and medical safeguards remain unfinished.

### Patient Confirmation allergy fix
The current working-tree fix in `backend/app/pipeline/clinical_facts.py` recognizes both `rash` and `rashes`, including `skin rashes`, as reported reactions and associates a follow-up reaction with the known allergy. The reaction retains its source message and is not flagged for clarification when reported; an allergy without a reported reaction remains unknown and requires clarification. The frontend fact type includes an optional `related_allergy` field. Regression coverage is in `backend/tests/test_pipeline_modules.py`.

Previous verification of this fix reported **2 new regression tests passed**, covering `I get a rash.`, `I get rashes.`, `My allergy causes skin rashes.`, and an allergy without a reaction. The full backend suite passed **78 tests**; the frontend TypeScript check and production build passed. Vite emitted configuration and large-chunk warnings. An initial concurrent verification attempt hit local thread/memory limits; sequential reruns passed. **Live CraftX was not tested**; these allergy regressions use deterministic extraction, not a live provider. Production records were not modified during the fix. These are results from that verification, not a claim that the checks were rerun for this README edit.

To run the backend suite with an isolated test database, from `backend/`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

The API tests create temporary SQLite databases; keep any manual tests and migrations isolated from the existing application database too.

## 10. Development workflow

Recommended workflow:

1. Open the repository root.
2. Run frontend commands from `frontend/`; use `backend/` for backend commands.
3. Install dependencies:
   ```powershell
   cd E:\Desktop\CaretAI\frontend
   npm.cmd install
   ```
4. Start the app:
   ```powershell
   cd E:\Desktop\CaretAI\frontend
   npm.cmd run dev
   ```
5. Make changes in `frontend/src/`.
6. Run a TypeScript check when needed:
   ```powershell
   cd E:\Desktop\CaretAI\frontend
   npx tsc --noEmit
   ```
7. Build for production:
   ```powershell
   cd E:\Desktop\CaretAI\frontend
   npm.cmd run build
   ```
8. Preview the production build:
   ```powershell
   cd E:\Desktop\CaretAI\frontend
   npm.cmd run preview
   ```
9. Check Git status without touching unrelated files:
   ```powershell
   git status --short
   git diff -- README.md
   git diff -- frontend
   ```

## 11. Summary

CARETAI includes a React + TypeScript frontend connected to a FastAPI demo backend using local SQLite or an explicitly configured shared Postgres database for account sessions and patient intake. The backend saves patient/caregiver conversations and drafts, and optionally uses CraftX with a deterministic fallback. Doctor verification and some UI flows remain demos; cloud hosting and production medical safeguards are not complete. Run the frontend from `frontend/` and the backend from `backend/`.

## 12. Exact commands documented

```powershell
cd E:\Desktop\CaretAI\frontend
npm.cmd install
npm.cmd run dev
```

## 13. Unresolved package-manager inconsistency

The repository currently contains `frontend/package-lock.json`, but no `frontend/pnpm-lock.yaml`. `.mise.toml` lists `pnpm`, which creates a lockfile/tooling inconsistency. For this repo, npm is the safest documented package manager until the configuration is reconciled.

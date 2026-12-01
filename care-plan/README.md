# CaretAI: Care Plan page

Patient portal **Care Plan** page, with the option to upload old prescriptions and test reports (PDF or photo).

Stack: React + TypeScript (Vite) · FastAPI (Python 3.10+) · PostgreSQL

The page is **read-only for the patient**. The care plan itself is written by the doctor side of the
project, which is not part of this build. Until that exists, load plans with `seed.py` (see below).

## 1. Start PostgreSQL
```bash
docker compose up -d
```
No Docker? Create a database named `caretai` in your own PostgreSQL and set `DATABASE_URL`
(see `backend/.env.example`). Tables are created automatically when the backend starts.

## 2. Backend
```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```
In a second terminal (same folder, venv active), add a care plan so the page has something to show:
```bash
python seed.py                    # sample plan from sample_care_plan.json
python seed.py my_plan.json       # or your own file, same shape as the sample
```
API docs: http://localhost:8000/docs

## 3. Frontend
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:5173

## What the page does
- Shows the patient's latest care plan: medications (morning / noon / night), diet & food,
  recommended tests, doctor's instructions and follow-up date
- Download Care Plan: print / save as PDF, or a text file
- **My records**: upload an *old prescription* or a *test report* as PDF, JPG, PNG or WEBP (up to 10 MB);
  view, download or remove files later

## API
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/care-plan?patient=name` | latest care plan (newest overall if `patient` is empty) |
| POST | `/api/uploads` | upload a record (multipart: `patient`, `kind` = `prescription` or `test_report`, `file`) |
| GET | `/api/uploads?patient=name` | list a patient's records |
| GET | `/api/uploads/{id}/file` | download a record (`?inline=true` to open in the browser) |
| DELETE | `/api/uploads/{id}` | remove a record |

## Before real use
There is no login yet, and records are identified by patient name and sequential ID, so anyone who can
reach the API can read them. Add authentication and per-patient access checks before storing real
medical documents. The sidebar items other than Care Plan, the bell, log-out and
"Start a Follow-up Visit" are layout only.

"""Import a validated care plan for one existing patient/caregiver account.

Usage: python import_care_plan.py ACCOUNT_EMAIL path/to/plan.json
This local operator command is not an authenticated doctor workflow.
"""
import json
import sys
from pathlib import Path
from care_plan_original.schemas import CarePlanIn
from app.database.client import database_connection
from app.api.care_plan import init_tables

if len(sys.argv) != 3:
    raise SystemExit("Usage: python import_care_plan.py ACCOUNT_EMAIL path/to/plan.json")
plan = CarePlanIn.model_validate_json(Path(sys.argv[2]).read_text(encoding="utf-8"))
with database_connection() as conn:
    init_tables(conn)
    user = conn.execute("SELECT id FROM users WHERE lower(email) = lower(?) AND role IN ('patient', 'caregiver')", (sys.argv[1],)).fetchone()
    if user is None:
        raise SystemExit("No patient or caregiver account found for that email.")
    conn.execute("INSERT INTO patient_care_plans (owner_id, plan_json) VALUES (?, ?)", (user["id"], json.dumps(plan.model_dump(mode="json"))))
print("Care plan imported for the selected account.")

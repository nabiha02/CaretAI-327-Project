"""Load a care plan into the database.

    python seed.py                 # uses sample_care_plan.json
    python seed.py my_plan.json    # your own file, same shape as the sample

If the file has no "follow_up_date", it is set to one week from today.
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from db import init_db, pool
from schemas import CarePlanIn
from store import insert_care_plan


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("sample_care_plan.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("follow_up_date", (date.today() + timedelta(days=7)).isoformat())
    plan = CarePlanIn.model_validate(data)

    pool.open(wait=True)
    try:
        init_db()
        with pool.connection() as conn:
            pid = insert_care_plan(conn, plan)
    finally:
        pool.close()
    print(f"Care plan #{pid} saved for {plan.patient_name}")


if __name__ == "__main__":
    main()

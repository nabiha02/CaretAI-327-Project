from schemas import CarePlanIn

PLAN_COLS = "id, patient_name, age, notes, follow_up_date, updated_by, updated_at"


def load_care_plan(conn, patient: str = "") -> dict | None:
    """Latest care plan for a patient (or the newest plan overall when no name is given)."""
    patient = patient.strip()
    if patient:
        row = conn.execute(
            f"""SELECT {PLAN_COLS} FROM care_plans
                WHERE lower(patient_name) = lower(%s) ORDER BY id DESC LIMIT 1""",
            (patient,),
        ).fetchone()
    else:
        row = conn.execute(
            f"SELECT {PLAN_COLS} FROM care_plans ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if row is None:
        return None

    pid = row["id"]
    medicines = conn.execute(
        """SELECT name, unit, morning, noon, night, meal, days
           FROM care_plan_medicines WHERE care_plan_id = %s ORDER BY position""",
        (pid,),
    ).fetchall()
    diet = conn.execute(
        """SELECT name, note, morning, noon, night
           FROM care_plan_diet WHERE care_plan_id = %s ORDER BY position""",
        (pid,),
    ).fetchall()
    tests = conn.execute(
        "SELECT name, note FROM care_plan_tests WHERE care_plan_id = %s ORDER BY position",
        (pid,),
    ).fetchall()
    return {
        **row,
        "updated_at": row["updated_at"].isoformat(),
        "follow_up_date": row["follow_up_date"].isoformat() if row["follow_up_date"] else None,
        "medicines": medicines,
        "diet": diet,
        "tests": tests,
    }


def insert_care_plan(conn, plan: CarePlanIn) -> int:
    pid = conn.execute(
        """INSERT INTO care_plans (patient_name, age, notes, follow_up_date, updated_by)
           VALUES (%s, %s, %s, %s, %s) RETURNING id""",
        (plan.patient_name.strip(), plan.age, plan.notes.strip(), plan.follow_up_date, plan.updated_by),
    ).fetchone()["id"]
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO care_plan_medicines
               (care_plan_id, position, name, unit, morning, noon, night, meal, days)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [
                (pid, i, m.name.strip(), m.unit, m.morning, m.noon, m.night, m.meal, m.days)
                for i, m in enumerate(plan.medicines)
            ],
        )
        cur.executemany(
            """INSERT INTO care_plan_diet (care_plan_id, position, name, note, morning, noon, night)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            [
                (pid, i, d.name.strip(), d.note.strip(), d.morning, d.noon, d.night)
                for i, d in enumerate(plan.diet)
            ],
        )
        cur.executemany(
            "INSERT INTO care_plan_tests (care_plan_id, position, name, note) VALUES (%s, %s, %s, %s)",
            [(pid, i, t.name.strip(), t.note.strip()) for i, t in enumerate(plan.tests)],
        )
    return pid

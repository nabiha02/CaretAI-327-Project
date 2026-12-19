"""Offline local setup. Run `python -m app.admin_setup --help` from backend/."""
import argparse
from getpass import getpass
import os
from pathlib import Path
import secrets
from uuid import uuid4
from app.core.auth import hash_password
from app.database.client import database_connection
from app.schemas.auth import AuthRegistration

def main():
    parser = argparse.ArgumentParser(description="Provision a local admin or create a separate synthetic demo database.")
    parser.add_argument("mode", choices=["create-admin", "seed-demo"])
    parser.add_argument("--db", required=True, help="Explicit SQLite database path; seed-demo requires a nonexistent file")
    args = parser.parse_args()
    path = Path(args.db).resolve()
    if args.mode == "seed-demo" and path.exists():
        parser.error("seed-demo refuses to modify an existing file")
    os.environ["CARETAI_DB_PATH"] = str(path)
    name = input("Administrator name: ")
    email = input("Administrator email: ")
    password = getpass("Administrator password (8+ characters, letters and numbers): ")
    if password != getpass("Confirm password: "):
        parser.error("Passwords do not match")
    try:
        user = AuthRegistration(full_name=name, email=email, password=password, role="patient")
    except ValueError:
        parser.error("Invalid name, email or password")
    del password
    with database_connection() as db:
        user_id = str(uuid4())
        db.execute("""INSERT INTO users (id, full_name, email, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, 'patient', datetime('now'))""", (user_id, user.full_name, user.email, hash_password(user.password)))
        db.execute("INSERT INTO admin_grants (user_id, created_at) VALUES (?, datetime('now'))", (user_id,))
        if args.mode == "seed-demo":
            for name, email, role in [("Avery Example", "avery@example.test", "patient"),
                                      ("Morgan Example", "morgan@example.test", "caregiver"),
                                      ("Jordan Example", "jordan@example.test", "doctor")]:
                db.execute("INSERT INTO users (id, full_name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?, datetime('now'))",
                    (str(uuid4()), name, email, hash_password(secrets.token_urlsafe(32)), role))
    print(f"Local administrator created in {path}. " + ("Synthetic accounts added." if args.mode == "seed-demo" else ""))

if __name__ == "__main__":
    main()

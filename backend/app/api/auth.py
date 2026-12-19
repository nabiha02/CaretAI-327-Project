"""Local account and cookie-session endpoints; separate from the demo UI login."""
import sqlite3
from typing import Annotated
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from app.core.auth import SESSION_COOKIE_NAME, create_session, current_user, hash_password, revoke_session, session_cookie_settings, verify_password
from app.database.client import database_connection
from app.schemas.auth import AuthCredentials, AuthRegistration, AuthUser

router = APIRouter(prefix="/auth", tags=["authentication"])
CurrentUser = Annotated[AuthUser, Depends(current_user)]

@router.post("/register", response_model=AuthUser, status_code=201)
def register_account(request: AuthRegistration, response: Response):
    user_id = str(uuid4())
    try:
        with database_connection() as db:
            db.execute("""INSERT INTO users (id, full_name, email, password_hash, role, date_of_birth,
                patient_name, patient_date_of_birth, caregiver_relationship, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""", (
                user_id, request.full_name, request.email, hash_password(request.password), request.role,
                request.date_of_birth.isoformat() if request.date_of_birth else None,
                request.patient_name, request.patient_date_of_birth.isoformat() if request.patient_date_of_birth else None,
                request.caregiver_relationship))
            token = create_session(db, user_id)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Account could not be created; email may already be in use") from exc
    response.set_cookie(SESSION_COOKIE_NAME, token, **session_cookie_settings())
    return {"id": user_id, **request.model_dump(exclude={"password"})}

@router.post("/login", response_model=AuthUser)
def sign_in(request: AuthCredentials, response: Response):
    with database_connection() as db:
        row = db.execute("""SELECT u.id, u.full_name, u.email, u.password_hash,
            CASE WHEN EXISTS (SELECT 1 FROM admin_grants a WHERE a.user_id=u.id) THEN 'admin' ELSE u.role END AS role,
            u.date_of_birth, u.patient_name, u.patient_date_of_birth, u.caregiver_relationship
            FROM users u WHERE u.email=? AND u.is_active=1""", (request.email,)).fetchone()
        if row is None or not verify_password(request.password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password")
        token = create_session(db, str(row["id"]))
        user = {key: row[key] for key in row.keys() if key != "password_hash"}
    response.set_cookie(SESSION_COOKIE_NAME, token, **session_cookie_settings())
    return user

@router.get("/me", response_model=AuthUser)
def get_session_user(user: CurrentUser): return user

@router.post("/logout", status_code=204)
def sign_out(request: Request, response: Response):
    revoke_session(request.cookies.get(SESSION_COOKIE_NAME))
    response.delete_cookie(SESSION_COOKIE_NAME, **{key: value for key, value in session_cookie_settings().items() if key != "max_age"})
    response.status_code = 204
    return response

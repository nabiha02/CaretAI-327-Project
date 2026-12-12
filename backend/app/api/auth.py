"""Registration and cookie-session authentication endpoints."""

import sqlite3
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.core.auth import (
    SESSION_COOKIE_NAME,
    create_session,
    current_user,
    hash_password,
    revoke_session,
    session_cookie_settings,
    verify_password,
)
from app.database.client import database_connection
from app.schemas.auth import AuthRegistration, AuthUser, AuthCredentials


router = APIRouter(prefix="/auth", tags=["authentication"])
CurrentUser = Annotated[dict[str, str], Depends(current_user)]


@router.post("/register", response_model=AuthUser, status_code=status.HTTP_201_CREATED)
def register_account(request: AuthRegistration, response: Response):
    """Create a unique account, hash its password, and establish a session."""
    user_id = str(uuid4())
    password_hash = hash_password(request.password)
    try:
        with database_connection() as connection:
            connection.execute(
                """INSERT INTO users (
                       id, full_name, email, password_hash, role, date_of_birth,
                       patient_name, patient_date_of_birth, caregiver_relationship, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
                (
                    user_id,
                    request.full_name,
                    request.email,
                    password_hash,
                    request.role,
                    request.date_of_birth.isoformat() if request.date_of_birth else None,
                    request.patient_name,
                    request.patient_date_of_birth.isoformat() if request.patient_date_of_birth else None,
                    request.caregiver_relationship,
                ),
            )
            raw_token = create_session(connection, user_id)
    except sqlite3.IntegrityError as exc:
        with database_connection() as connection:
            existing = connection.execute("SELECT 1 FROM users WHERE email = ?", (request.email,)).fetchone()
        if existing:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists") from exc
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not create the account") from exc

    response.set_cookie(SESSION_COOKIE_NAME, raw_token, **session_cookie_settings())
    return {
        "id": user_id,
        "full_name": request.full_name,
        "email": request.email,
        "role": request.role,
        "date_of_birth": request.date_of_birth,
        "patient_name": request.patient_name,
        "patient_date_of_birth": request.patient_date_of_birth,
        "caregiver_relationship": request.caregiver_relationship,
    }


@router.post("/login", response_model=AuthUser)
def sign_in(request: AuthCredentials, response: Response):
    """Verify credentials and return an HttpOnly, persistent session cookie."""
    with database_connection() as connection:
        row = connection.execute(
            """SELECT id, full_name, email, password_hash, role, date_of_birth,
                      patient_name, patient_date_of_birth, caregiver_relationship
               FROM users WHERE email = ?""",
            (request.email,),
        ).fetchone()
        if row is None or not verify_password(request.password, row["password_hash"]):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
        raw_token = create_session(connection, str(row["id"]))
        user = {key: row[key] for key in (
            "id", "full_name", "email", "role", "date_of_birth", "patient_name",
            "patient_date_of_birth", "caregiver_relationship",
        )}

    response.set_cookie(SESSION_COOKIE_NAME, raw_token, **session_cookie_settings())
    return user


@router.get("/me", response_model=AuthUser)
def get_session_user(user: CurrentUser):
    """Return the authenticated account without credential material."""
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def sign_out(request: Request, response: Response):
    """Revoke this browser's session and clear its cookie."""
    revoke_session(request.cookies.get(SESSION_COOKIE_NAME))
    response.delete_cookie(SESSION_COOKIE_NAME, **{key: value for key, value in session_cookie_settings().items() if key != "max_age"})
    response.status_code = status.HTTP_204_NO_CONTENT
    return response

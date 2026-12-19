"""Local account authentication schemas."""
import re
from datetime import date
from typing import Literal
from pydantic import BaseModel, Field, field_validator

EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

class AuthCredentials(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=8, max_length=1024)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        if not isinstance(value, str) or not EMAIL_PATTERN.fullmatch(value.strip().casefold()):
            raise ValueError("Enter a valid email address")
        return value.strip().casefold()

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):
        if not any(c.isalpha() for c in value) or not any(c.isdigit() for c in value):
            raise ValueError("Use at least 8 characters with a letter and a number")
        return value

class AuthRegistration(AuthCredentials):
    full_name: str = Field(..., min_length=1, max_length=120)
    role: Literal["patient", "caregiver", "doctor"] = "patient"
    date_of_birth: date | None = None
    patient_name: str | None = Field(default=None, max_length=120)
    patient_date_of_birth: date | None = None
    caregiver_relationship: str | None = Field(default=None, max_length=80)

    @field_validator("full_name")
    @classmethod
    def normalize_name(cls, value):
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter your full name")
        return value

    @field_validator("date_of_birth", "patient_date_of_birth")
    @classmethod
    def reject_future_dates(cls, value):
        if value and value > date.today():
            raise ValueError("Date of birth cannot be in the future")
        return value

class AuthUser(BaseModel):
    id: str
    full_name: str
    email: str
    role: Literal["patient", "caregiver", "doctor", "admin"]
    date_of_birth: date | None = None
    patient_name: str | None = None
    patient_date_of_birth: date | None = None
    caregiver_relationship: str | None = None

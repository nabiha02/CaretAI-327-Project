"""Request and response schemas for account authentication."""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator


EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

DoctorSpecialty = Literal[
    "General Medicine", "Cardiology", "Dermatology", "Endocrinology",
    "Gastroenterology", "Neurology", "Orthopedics", "Pediatrics",
    "Pulmonology", "Psychiatry", "Obstetrics and Gynecology", "Other",
]


class AuthCredentials(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=8, max_length=1024)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Enter a valid email address")
        normalized = value.strip().casefold()
        if len(normalized) > 320 or not EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("Enter a valid email address")
        return normalized

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if not any(character.isalpha() for character in value) or not any(character.isdigit() for character in value):
            raise ValueError("Use at least 8 characters with a letter and a number")
        return value


class AuthRegistration(AuthCredentials):
    full_name: str = Field(..., min_length=1, max_length=120)
    role: Literal["patient", "caregiver", "doctor"] = "patient"
    date_of_birth: date | None = None
    patient_name: str | None = Field(default=None, max_length=120)
    patient_date_of_birth: date | None = None
    caregiver_relationship: str | None = Field(default=None, max_length=80)
    specialty: DoctorSpecialty | None = None

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Enter your full name")
        return normalized

    @field_validator("patient_name")
    @classmethod
    def normalize_patient_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        return normalized or None

    @field_validator("date_of_birth", "patient_date_of_birth")
    @classmethod
    def reject_future_birth_dates(cls, value: date | None) -> date | None:
        if value is not None and value > date.today():
            raise ValueError("Date of birth cannot be in the future")
        return value

    @field_validator("caregiver_relationship")
    @classmethod
    def normalize_relationship(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        return normalized or None


class AuthUser(BaseModel):
    id: str
    full_name: str
    email: str
    role: Literal["patient", "caregiver", "doctor"]
    date_of_birth: date | None = None
    patient_name: str | None = None
    patient_date_of_birth: date | None = None
    caregiver_relationship: str | None = None
    specialty: DoctorSpecialty | None = None

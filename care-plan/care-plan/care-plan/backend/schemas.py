"""Shape of a care plan. Used to validate the data loaded by seed.py."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Unit = Literal["tablet", "capsule", "spoon", "ml", "drop"]


class _Doses(BaseModel):
    morning: float = Field(ge=0, le=4)
    noon: float = Field(ge=0, le=4)
    night: float = Field(ge=0, le=4)

    @model_validator(mode="after")
    def needs_a_dose(self):
        if self.morning + self.noon + self.night == 0:
            raise ValueError("at least one of morning, noon or night must be above 0")
        return self


class Medicine(_Doses):
    name: str = Field(min_length=1, max_length=120)
    unit: Unit = "tablet"
    meal: Literal["Before meal", "After meal", "Any time"] = "Any time"
    days: int = Field(ge=1, le=365)


class DietItem(_Doses):
    name: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=300)


class TestItem(BaseModel):
    __test__ = False  # not a pytest class
    name: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=300)


class CarePlanIn(BaseModel):
    patient_name: str = Field(min_length=1, max_length=120)
    age: int | None = Field(default=None, ge=0, le=130)
    notes: str = Field(default="", max_length=1000)
    follow_up_date: date | None = None
    updated_by: str = Field(default="Doctor", max_length=80)
    medicines: list[Medicine] = Field(min_length=1, max_length=30)
    diet: list[DietItem] = Field(default_factory=list, max_length=30)
    tests: list[TestItem] = Field(default_factory=list, max_length=30)

"""Shared types. Enum values preserve the frozen specification vocabulary."""

from datetime import date
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class DomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_default=True)


UnitInterval = Annotated[float, Field(ge=0, le=1)]
NonNegative = Annotated[float, Field(ge=0)]
Identifier = Annotated[str, Field(min_length=1)]


class DatePrecision(str, Enum):
    DAY = "DAY"
    MONTH = "MONTH"
    YEAR = "YEAR"
    UNKNOWN = "UNKNOWN"


class DateValue(DomainModel):
    raw: str
    year: Annotated[int, Field(strict=True, ge=1, le=9999)] | None = None
    month: Annotated[int, Field(strict=True, ge=1, le=12)] | None = None
    day: Annotated[int, Field(strict=True, ge=1, le=31)] | None = None
    precision: DatePrecision
    is_present: bool = False

    @model_validator(mode="after")
    def validate_precision(self) -> "DateValue":
        # Present is a marker, not a date resolved using the machine clock.
        components = (self.year is not None, self.month is not None, self.day is not None)
        expected = {
            DatePrecision.UNKNOWN: (False, False, False),
            DatePrecision.YEAR: (True, False, False),
            DatePrecision.MONTH: (True, True, False),
            DatePrecision.DAY: (True, True, True),
        }
        if components != expected[self.precision]:
            raise ValueError("Date components must agree with precision")
        if self.is_present and self.precision != DatePrecision.UNKNOWN:
            raise ValueError("Present must remain unresolved with UNKNOWN precision")
        if self.precision == DatePrecision.DAY:
            date(self.year, self.month, self.day)
        return self


class CandidateAssertion(str, Enum):
    USED = "USED"
    STATED = "STATED"
    LEARNING = "LEARNING"
    ASPIRATIONAL = "ASPIRATIONAL"
    NEGATED = "NEGATED"
    OBTAINED = "OBTAINED"
    PREPARING = "PREPARING"
    STUDYING = "STUDYING"
    UNKNOWN = "UNKNOWN"


class Category(str, Enum):
    TECHNICAL = "technical"
    EXPERIENCE = "experience"
    EDUCATION = "education"
    SOFT_SKILL = "soft_skill"
    LANGUAGE = "language"
    CERTIFICATION = "certification"


class ReviewItem(DomainModel):
    id: Identifier
    message: str
    source_id: str | None = None
    mandatory: bool
    resolved: bool = False
    details: dict[str, JsonValue] = Field(default_factory=dict)

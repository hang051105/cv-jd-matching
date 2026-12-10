from enum import Enum

from pydantic import Field, JsonValue, model_validator
from pymongo import ASCENDING, IndexModel

from app.domain.common import DomainModel

from .base import BaseDocument


class LanguageConversionStatus(str, Enum):
    """Same lifecycle as taxonomy reference versions; no transitions here."""
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    PUBLISHED = "PUBLISHED"
    DEPRECATED = "DEPRECATED"


class CEFRLevel(str, Enum):
    A1 = "A1"
    A2 = "A2"
    B1 = "B1"
    B2 = "B2"
    C1 = "C1"
    C2 = "C2"


class LanguageConversionMapping(DomainModel):
    test_name: str = Field(min_length=1)
    min_score: float
    max_score: float
    min_inclusive: bool = Field(default=True, strict=True)
    max_inclusive: bool = Field(default=True, strict=True)
    cefr_level: CEFRLevel

    @model_validator(mode="after")
    def valid_interval(self) -> "LanguageConversionMapping":
        if not self.test_name.strip():
            raise ValueError("test_name must not be blank")
        if self.min_score > self.max_score:
            raise ValueError("min_score must not exceed max_score")
        if self.min_score == self.max_score and not (self.min_inclusive and self.max_inclusive):
            raise ValueError("A singleton range must include its endpoint")
        return self


class LanguageConversionTable(BaseDocument):
    version: str = Field(min_length=1)
    source: str = Field(min_length=1)
    references: list[str] = Field(default_factory=list)
    mappings: list[LanguageConversionMapping]
    status: LanguageConversionStatus = LanguageConversionStatus.DRAFT
    provenance: dict[str, JsonValue] = Field(default_factory=dict)

    class Settings(BaseDocument.Settings):
        name = "language_conversion_tables"
        indexes = [IndexModel([("version", ASCENDING)], unique=True, name="uq_language_conversion_version")]

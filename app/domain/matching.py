"""Structured match outputs; no matcher, ranking, or explanation generation."""

from enum import Enum

from pydantic import Field

from .common import DomainModel, Identifier, NonNegative, UnitInterval
from .entity import NormalizationMethod
from .evidence import Evidence
from .scoring import ScoreBreakdown


class MatchingStatus(str, Enum):
    SATISFIED = "SATISFIED"
    PARTIAL = "PARTIAL"
    MISSING = "MISSING"
    UNKNOWN = "UNKNOWN"


class ExperienceBreakdown(DomainModel):
    employment_ids: list[str] = Field(default_factory=list)
    relevant_years: NonNegative | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class RequirementMatch(DomainModel):
    requirement_id: Identifier
    status: MatchingStatus
    candidate_mention_ids: list[str] = Field(default_factory=list)
    candidate_fact_ids: list[str] = Field(default_factory=list)
    normalization_method: NormalizationMethod | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    confidence: UnitInterval | None = None
    explanation: str | None = None
    experience_breakdown: ExperienceBreakdown | None = None
    children: list["RequirementMatch"] = Field(default_factory=list)


class MatchingVersions(DomainModel):
    taxonomy_version: Identifier
    language_conversion_version: Identifier
    jd_extractor_version: Identifier
    cv_extractor_version: Identifier
    matcher_version: Identifier
    active_scoring_config_version: Identifier
    jd_text_hash: Identifier
    cv_text_hash: Identifier


class MatchingResult(DomainModel):
    application_id: Identifier
    submission_id: Identifier
    job_version_id: Identifier
    cv_extraction_id: Identifier
    requirement_matches: list[RequirementMatch] = Field(default_factory=list)
    scores: ScoreBreakdown
    overall_confidence: UnitInterval | None = None
    rank: int | None = Field(default=None, ge=1, strict=True)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    interview_questions: list[str] = Field(default_factory=list)
    versions: MatchingVersions

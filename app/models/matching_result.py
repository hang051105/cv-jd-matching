from beanie import PydanticObjectId
from pydantic import AwareDatetime, Field, JsonValue
from pymongo import ASCENDING, IndexModel

from app.domain.common import DomainModel, UnitInterval
from app.domain.matching import RequirementMatch
from app.domain.scoring import CategoryScore, RequirementScore, ScoreBreakdown

from .base import MutableDocument, VersionNumber, utc_now


class ScoringSnapshot(DomainModel):
    """Previous scoring state; preserves scores and displayed summaries on rescore."""
    scoring_config_version: VersionNumber
    scores: ScoreBreakdown
    rank: int | None = Field(default=None, ge=1, strict=True)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    recorded_at: AwareDatetime = Field(default_factory=utc_now)
    scoring_snapshot: dict[str, JsonValue] | None = None
    explanation_snapshot: dict[str, JsonValue] | None = None

    scorer_version: str | None = None


class MatchingResult(MutableDocument):
    is_active: bool = Field(default=True, strict=True)
    application_id: PydanticObjectId
    submission_id: PydanticObjectId
    job_version_id: PydanticObjectId
    cv_extraction_id: PydanticObjectId
    requirement_matches: list[RequirementMatch] = Field(default_factory=list)
    requirement_scores: list[RequirementScore] = Field(default_factory=list)
    category_scores: list[CategoryScore] = Field(default_factory=list)
    required_score: float | None = Field(default=None, ge=0, le=100)
    preferred_score: float | None = Field(default=None, ge=0, le=100)
    final_score: float | None = Field(default=None, ge=0, le=100)
    overall_confidence: UnitInterval | None = None
    rank: int | None = Field(default=None, ge=1, strict=True)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    interview_questions: list[str] = Field(default_factory=list)
    scoring_history: list[ScoringSnapshot] = Field(default_factory=list)
    taxonomy_version: str = Field(min_length=1)
    language_conversion_version: str = Field(min_length=1)
    jd_extractor_version: str = Field(min_length=1)
    cv_extractor_version: str = Field(min_length=1)
    matcher_version: str = Field(min_length=1)
    active_scoring_config_version: VersionNumber
    jd_text_hash: str = Field(min_length=1)
    cv_text_hash: str = Field(min_length=1)
    matching_snapshot: dict[str, JsonValue] | None = None
    scoring_snapshot: dict[str, JsonValue] | None = None
    explanation_snapshot: dict[str, JsonValue] | None = None
    jd_normalization_id: str | None = None
    cv_normalization_id: str | None = None

    class Settings(MutableDocument.Settings):
        name = "matching_results"
        # Nonunique: reruns must not overwrite an earlier matching result.
        indexes = [
            IndexModel([("submission_id", ASCENDING), ("job_version_id", ASCENDING)],
                       unique=True, partialFilterExpression={"is_active": True}, name="uq_active_matching_result"),
            IndexModel([("application_id", ASCENDING), ("submission_id", ASCENDING), ("job_version_id", ASCENDING)], name="ix_matching_context"),
            IndexModel([("job_version_id", ASCENDING), ("active_scoring_config_version", ASCENDING)], name="ix_matching_versions"),
        ]

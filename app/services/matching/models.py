from datetime import date
from typing import Any

from pydantic import Field
from app.domain.common import DomainModel
from app.domain.matching import RequirementMatch
from app.domain.requirement import RequirementAtom, RequirementClause, RequirementExpression
from app.services.temporal_engine.models import TemporalResult

MATCHER_VERSION = 'matching-2.35.0'


class MatchAudit(DomainModel):
    atom: RequirementAtom | None = None
    expression_type: str
    primary_candidate_mention_id: str | None = None
    assertions: dict[str, str] = Field(default_factory=dict)
    authorities: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    temporal: TemporalResult | None = None
    industry_temporal: TemporalResult | None = None
    language_comparisons: list[dict[str, Any]] = Field(default_factory=list)
    count_candidates: list[dict[str, str]] = Field(default_factory=list)
    # Presentation snapshots of the already selected match, not new decisions.
    required_concept_label: str | None = None
    candidate_concept_label: str | None = None
    matched_group_label: str | None = None
    primary_equivalent: bool | None = None
    semantic_similarity: float | None = None
    semantic_model: str | None = None
    semantic_threshold: float | None = None
    semantic_revision: str | None = None
    taxonomy_relation_type: str | None = None
    taxonomy_relation_direction: str | None = None
    taxonomy_relation_path: list[str] = Field(default_factory=list)


class MatchingDraft(DomainModel):
    """Unscored service result; existing MatchingResult needs Phase 9 fields."""
    requirement_matches: list[RequirementMatch]
    requirement_clauses: list[RequirementClause]
    requirement_tree: RequirementExpression | None
    # Tree paths distinguish repeated atoms evaluated under different qualifiers.
    audit: dict[str, MatchAudit]
    taxonomy_version: str
    jd_extractor_version: str
    cv_extractor_version: str
    matcher_version: str = MATCHER_VERSION
    language_conversion_version: str | None = None
    reference_date: date


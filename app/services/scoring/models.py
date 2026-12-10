"""Nullable drafts keep undefined business scores distinct from known zero."""
from decimal import Decimal
from typing import Annotated, Any

from pydantic import Field

from app.domain.common import Category, DomainModel, Identifier
from app.domain.scoring import ScoringConfig

Fraction = Annotated[Decimal, Field(ge=0, le=1)]
SCORER_VERSION = 'scoring-2.27.1'


class RequirementScoreDraft(DomainModel):
    requirement_id: Identifier
    path: str
    category: Category | None = None
    education_component: str | None = None
    score: Fraction | None = None
    evidence_factor: Fraction | None = None
    concept_factor: Fraction | None = None
    concept_factor_cap: Fraction | None = None
    importance: str | None = None
    requiredness: str | None = None
    importance_weight: Decimal | None = None
    children: list['RequirementScoreDraft'] = Field(default_factory=list)
    inputs: dict[str, Any] = Field(default_factory=dict)
    diagnostics: list[str] = Field(default_factory=list)


class CategoryScoreDraft(DomainModel):
    category: Category
    active: bool
    score: Fraction | None = None
    effective_weight: Fraction | None = None
    component_scores: dict[str, Decimal | None] = Field(default_factory=dict)
    diagnostics: list[str] = Field(default_factory=list)


class ScoringDraft(DomainModel):
    requirement_scores: list[RequirementScoreDraft]
    category_scores: list[CategoryScoreDraft]
    final_score: Annotated[Decimal, Field(ge=0, le=100)] | None = None
    required_score: Annotated[Decimal, Field(ge=0, le=100)] | None = None
    preferred_score: Annotated[Decimal, Field(ge=0, le=100)] | None = None
    active_scoring_config_version: Identifier
    scoring_config: ScoringConfig
    scorer_version: str = SCORER_VERSION
    taxonomy_version: str
    matcher_version: str
    jd_extractor_version: str
    cv_extractor_version: str
    language_conversion_version: str | None
    importance_overrides: dict[str, str] = Field(default_factory=dict)
    diagnostics: list[str] = Field(default_factory=list)
    # Phase 9 remains nullable. A production workflow may explicitly resolve
    # selected candidate-evidence uncertainties to a conservative lower bound;
    # that policy is recorded here for reproducibility.
    runtime_resolution_policy: str | None = None


"""Legacy specification defaults plus approved small-credit technology caps; no scoring calculations."""

from math import isclose

from pydantic import Field, model_validator

from .common import Category, DomainModel, Identifier, NonNegative, UnitInterval


class CategoryWeights(DomainModel):
    technical: UnitInterval = 0.35
    experience: UnitInterval = 0.30
    education: UnitInterval = 0.15
    soft_skill: UnitInterval = 0.10
    language: UnitInterval = 0.05
    certification: UnitInterval = 0.05

    @model_validator(mode="after")
    def validate_total(self) -> "CategoryWeights":
        if not isclose(sum(self.model_dump().values()), 1.0, rel_tol=0, abs_tol=1e-9):
            raise ValueError("Category weights must sum to 1")
        return self


class ImportanceWeights(DomainModel):
    high: NonNegative = 3.0
    normal: NonNegative = 2.0
    low: NonNegative = 1.0


class EvidenceWeights(DomainModel):
    used: UnitInterval = 1.00
    stated_technical: UnitInterval = 0.85
    stated_soft_skill: UnitInterval = 1.00
    learning: UnitInterval = 0.40
    aspirational: UnitInterval = 0.40


class ConceptWeights(DomainModel):
    exact: UnitInterval = 1.00
    alias: UnitInterval = 1.00
    group_specific: UnitInterval = 0.75
    direct_related_specific: UnitInterval = 0.50
    same_group_specific: UnitInterval = 0.25
    semantic_specific_max: UnitInterval = 0.25
    group_equivalent: UnitInterval = 1.00
    semantic_equivalent: UnitInterval = 0.85


class RoleWeights(DomainModel):
    # ROLE_CREDIT_TIERS_V1 (user decision 20/11/2026): a held title that is not the
    # required one, nor a reviewed equivalent, earns at most its tier of the criterion.
    exact: UnitInterval = 1.00          # same concept, alias, reviewed equivalent
    narrower: UnitInterval = 0.70       # held title is a specialisation of the required one
    related: UnitInterval = 0.50        # reviewed RELATED_TO relation
    broader: UnitInterval = 0.40        # held title is more general than the required one
    same_group: UnitInterval = 0.25     # same classification group, different specialty
    semantic: UnitInterval = 0.25       # semantic similarity only
    allowed_related: UnitInterval = 0.85   # JD says 'or related / tương đương'
    allowed_semantic: UnitInterval = 0.50


class CertificationWeights(DomainModel):
    exact_obtained: UnitInterval = 1.00
    related_obtained: UnitInterval = 0.80
    exact_preparing: UnitInterval = 0.60
    related_preparing: UnitInterval = 0.25


class EducationWeights(DomainModel):
    degree: UnitInterval = 0.40
    major: UnitInterval = 0.60
    # Decision 13/11/2026: still studying, correct major, study year undeterminable.
    studying_unknown_year: UnitInterval = 0.40

    @model_validator(mode="after")
    def validate_total(self) -> "EducationWeights":
        if not isclose(self.degree + self.major, 1.0, rel_tol=0, abs_tol=1e-9):
            raise ValueError("Education weights must sum to 1")
        return self


class SpecialRules(DomainModel):
    strict_gt_boundary_score: UnitInterval = 0.95
    experience_role_duration_weight: UnitInterval = 0.80
    experience_industry_weight: UnitInterval = 0.20

    @model_validator(mode='after')
    def validate_experience_weights(self):
        if not isclose(self.experience_role_duration_weight + self.experience_industry_weight, 1.0, abs_tol=1e-9):
            raise ValueError('Experience component weights must sum to 1')
        return self


class ScoringConfig(DomainModel):
    # Persistence identity/version/activation belong to Phase 2.
    category_weights: CategoryWeights = Field(default_factory=CategoryWeights)
    importance_weights: ImportanceWeights = Field(default_factory=ImportanceWeights)
    evidence_weights: EvidenceWeights = Field(default_factory=EvidenceWeights)
    concept_weights: ConceptWeights = Field(default_factory=ConceptWeights)
    role_weights: RoleWeights = Field(default_factory=RoleWeights)
    certification_weights: CertificationWeights = Field(default_factory=CertificationWeights)
    education_weights: EducationWeights = Field(default_factory=EducationWeights)
    special_rules: SpecialRules = Field(default_factory=SpecialRules)


class RequirementScore(DomainModel):
    requirement_id: Identifier
    score: UnitInterval


class CategoryScore(DomainModel):
    category: Category
    score: UnitInterval
    effective_weight: UnitInterval


class ScoreBreakdown(DomainModel):
    requirement_scores: list[RequirementScore] = Field(default_factory=list)
    category_scores: list[CategoryScore] = Field(default_factory=list)
    # Summary/tie-break metrics use 0–100; absent pool is N/A, never zero.
    required_score: float | None = Field(default=None, ge=0, le=100)
    preferred_score: float | None = Field(default=None, ge=0, le=100)
    final_score: float | None = Field(default=None, ge=0, le=100)

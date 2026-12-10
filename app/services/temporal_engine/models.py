"""Service DTOs only; never stored on candidate extraction documents."""
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.domain.common import DomainModel, DateValue
from app.domain.evidence import Evidence
from app.domain.requirement import ExperienceConstraint
from app.domain.scoring import RoleWeights

Basis = Literal['MONTH', 'YEAR', 'DAY']


class TemporalInterval(DomainModel):
    bound_kind: Literal['EXACT', 'LOWER_BOUND'] = 'EXACT'
    basis: Basis | None = None
    start: int | None = None
    end: int | None = None
    raw_months: Decimal | None = None
    raw_days: int | None = None
    warnings: list[str] = Field(default_factory=list)


class RoleRelevance(DomainModel):
    factor: Decimal | None
    authority: Literal['UNCONSTRAINED', 'EXACT_ALIAS', 'EXPLICIT_ROLE_BRANCH', 'TAXONOMY', 'SEMANTIC', 'SOURCE_TITLE_LITERAL', 'UNRELATED', 'UNRESOLVED']
    reason: str


class EmploymentTemporal(DomainModel):
    employment_id: str
    role_mention_id: str | None
    industry_mention_id: str | None
    start_date: DateValue | None
    end_date: DateValue | None
    interval: TemporalInterval
    employment_contribution: Decimal | None
    role_relevance: RoleRelevance
    industry_eligible: bool | None
    effective_contribution: Decimal | None
    weighted_months: Decimal | None = None
    weighted_days: Decimal | None = None
    disposition: Literal['INCLUDED', 'EXCLUDED', 'UNRESOLVED']
    reason: str
    evidence: list[Evidence]


class OverlapSegment(DomainModel):
    basis: Basis
    start: int
    end: int
    employment_ids: list[str]
    winning_employment_ids: list[str]
    contribution: Decimal
    weighted_months: Decimal | None = None
    weighted_days: Decimal | None = None


class TemporalResult(DomainModel):
    reference_date: date
    taxonomy_version: str
    engine_version: str = 'temporal-engine-v1.9.0'
    industry_mention_groups: list[list[str]] = Field(default_factory=list)
    industry_scope_applied: bool = True
    requirement: ExperienceConstraint
    role_weights: RoleWeights
    employments: list[EmploymentTemporal]
    segments: list[OverlapSegment]
    complete: bool
    # Subtotals are explicit: unknown work must not masquerade as a known total.
    known_months: Decimal | None
    known_days: Decimal | None
    relevant_months: Decimal | None
    # ROLE_CREDIT_TIERS_V1 audit: months held per relevance tier and the credited total.
    role_credit_tiers: dict | None = None
    relevant_days: Decimal | None
    warnings: list[str]

    @property
    def relevant_years(self) -> Decimal | None:
        return self.relevant_months / Decimal(12) if self.relevant_months is not None else None


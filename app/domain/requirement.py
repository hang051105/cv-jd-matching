"""Requirement structure. No expression evaluation or numeric matching here."""

from enum import Enum
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .common import Category, DomainModel, Identifier, ReviewItem
from .entity import EntityMention
from .evidence import Evidence


class Requiredness(str, Enum):
    REQUIRED = "REQUIRED"
    PREFERRED = "PREFERRED"
    RESPONSIBILITY = "RESPONSIBILITY"
    INFORMATIONAL = "INFORMATIONAL"


class RequirementImportance(str, Enum):
    HIGH = "HIGH"
    NORMAL = "NORMAL"
    LOW = "LOW"


class ExpressionType(str, Enum):
    ATOM = "ATOM"
    ALL_OF = "ALL_OF"
    ANY_OF = "ANY_OF"
    OPEN_ANY_OF = "OPEN_ANY_OF"
    AT_LEAST_N = "AT_LEAST_N"
    AMBIGUOUS = "AMBIGUOUS"


class NumericComparator(str, Enum):
    EQ = "EQ"
    GT = "GT"
    GTE = "GTE"
    LT = "LT"
    LTE = "LTE"
    BETWEEN = "BETWEEN"


class MentionQualifier(str, Enum):
    NORMAL = "NORMAL"
    EXAMPLE = "EXAMPLE"  # Legacy storage only; evaluated identically to NORMAL.
    EQUIVALENT_ALLOWED = "EQUIVALENT_ALLOWED"
    RELATED_ALLOWED = "RELATED_ALLOWED"
    GENERIC_CAPABILITY = "GENERIC_CAPABILITY"


class NumericConstraint(DomainModel):
    comparator: NumericComparator
    value: float
    upper_value: float | None = None
    unit: str | None = None
    comparator_inferred: bool = False

    @model_validator(mode="after")
    def validate_range(self) -> "NumericConstraint":
        if self.comparator == NumericComparator.BETWEEN:
            if self.upper_value is None or self.upper_value < self.value:
                raise ValueError("BETWEEN requires an ordered upper_value")
        elif self.upper_value is not None:
            raise ValueError("upper_value is only valid for BETWEEN")
        return self


class ExperienceConstraint(DomainModel):
    # Source bounds are retained. Since 13/11/2026 a BETWEEN range is scored as its
    # minimum (engine_pipeline.range_as_minimum); explicit LT/LTE maxima still cap.
    duration: NumericConstraint
    role_mention_id: str | None = None
    industry_mention_id: str | None = None


class RequirementAtom(DomainModel):
    id: Identifier
    category: Category
    mention_ids: list[str] = Field(default_factory=list)
    qualifier: MentionQualifier = MentionQualifier.NORMAL
    numeric_constraint: NumericConstraint | None = None
    # Explicit skill duration, scored from directly linked dated employment evidence.
    skill_duration: NumericConstraint | None = None
    # Source scope that cannot yet be expressed by the available scorer.
    unsupported_scope: str | None = None
    experience_constraint: ExperienceConstraint | None = None
    evidence: Annotated[list[Evidence], Field(min_length=1)]
    # Recruiter-local interpretation, never a global taxonomy identity.
    resolution_status: Literal['UNRESOLVED', 'RECRUITER_CONFIRMED_CUSTOM', 'RESOLVED'] | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_fingerprint: str | None = None
    selected_concept_id: str | None = None


class RequirementExpression(DomainModel):
    type: ExpressionType
    atom_id: str | None = None
    children: list["RequirementExpression"] = Field(default_factory=list)
    source_text: str | None = None
    min_count: int | None = None
    accepted_concept_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_structure(self) -> "RequirementExpression":
        if self.type == ExpressionType.ATOM:
            if not self.atom_id or self.children:
                raise ValueError("ATOM requires atom_id and no children")
        else:
            if self.atom_id is not None:
                raise ValueError("Only ATOM may reference atom_id")
            if self.type != ExpressionType.AMBIGUOUS and not self.children:
                raise ValueError("Logical expression requires children")
            if self.type == ExpressionType.AMBIGUOUS and not (self.source_text or self.children):
                raise ValueError("AMBIGUOUS must retain source text or unresolved children")
        if self.type == ExpressionType.AT_LEAST_N:
            if self.min_count is None or self.min_count < 2 or self.min_count > len(self.children):
                raise ValueError("AT_LEAST_N requires 2 <= min_count <= children")
        elif self.min_count is not None or self.accepted_concept_ids:
            raise ValueError("Count metadata belongs only to AT_LEAST_N")
        return self


class RequirementClause(DomainModel):
    id: Identifier
    scope: str | None = None
    requiredness: Requiredness
    importance: RequirementImportance | None = None
    expression: RequirementExpression
    evidence: Annotated[list[Evidence], Field(min_length=1)]

    @model_validator(mode="after")
    def set_specified_default_importance(self) -> "RequirementClause":
        if self.importance is None:
            if self.requiredness == Requiredness.REQUIRED:
                self.importance = RequirementImportance.NORMAL
            elif self.requiredness == Requiredness.PREFERRED:
                self.importance = RequirementImportance.LOW
        # No invented importance for RESPONSIBILITY or INFORMATIONAL.
        return self


class JDExtractionResult(DomainModel):
    document_id: Identifier
    mentions: list[EntityMention] = Field(default_factory=list)
    requirement_atoms: list[RequirementAtom] = Field(default_factory=list)
    requirement_clauses: list[RequirementClause] = Field(default_factory=list)
    requirement_tree: RequirementExpression | None = None
    review_items: list[ReviewItem] = Field(default_factory=list)
    taxonomy_version: Identifier
    extractor_version: Identifier

from enum import Enum
from pydantic import Field

from .common import CandidateAssertion, DomainModel, Identifier, UnitInterval
from .evidence import Evidence


class EntityType(str, Enum):
    TECHNICAL_SKILL = "TECHNICAL_SKILL"
    SOFT_SKILL = "SOFT_SKILL"
    ROLE = "ROLE"
    INDUSTRY = "INDUSTRY"
    DEGREE = "DEGREE"
    MAJOR = "MAJOR"
    CERTIFICATION = "CERTIFICATION"
    LANGUAGE = "LANGUAGE"
    CAPABILITY = "CAPABILITY"
    COMPANY = "COMPANY"
    SCHOOL = "SCHOOL"
    PERSON = "PERSON"
    DATE = "DATE"
    SCORE = "SCORE"


class NormalizationMethod(str, Enum):
    EXACT = "EXACT"
    ALIAS = "ALIAS"
    GROUP = "GROUP"
    SEMANTIC = "SEMANTIC"
    UNRESOLVED = "UNRESOLVED"
    RECRUITER_SELECTED = "RECRUITER_SELECTED"


class SemanticSuggestion(DomainModel):
    concept_id: Identifier
    canonical: str
    entity_type: EntityType
    similarity: UnitInterval
    model: Identifier
    taxonomy_version: Identifier
    context_similarity: UnitInterval | None = None
    query_text: str | None = None
    model_revision: str | None = None


class EntityMention(DomainModel):
    id: Identifier
    entity_type: EntityType
    surface: str
    concept_id: str | None = None
    canonical_name: str | None = None
    normalization_method: NormalizationMethod
    normalization_score: UnitInterval | None = None
    evidence: Evidence
    semantic_suggestions: list[SemanticSuggestion] = Field(default_factory=list)
    detection_reasons: list[str] = Field(default_factory=list)
    detection_metadata: dict[str, str | float] = Field(default_factory=dict)


class CandidateMention(EntityMention):
    assertion: CandidateAssertion

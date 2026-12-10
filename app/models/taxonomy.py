from enum import Enum
from unicodedata import normalize

from pydantic import AwareDatetime, Field, JsonValue, model_validator
from pymongo import ASCENDING, IndexModel

from app.domain.common import DomainModel
from app.domain.entity import EntityType

from .base import BaseDocument


class RelationType(str, Enum):
    RELATED_TO = "RELATED_TO"
    SPECIALIZATION_OF = "SPECIALIZATION_OF"
    PARENT_OF = "PARENT_OF"
    EQUIVALENT_TO = "EQUIVALENT_TO"


class TaxonomyRelation(DomainModel):
    type: RelationType
    target_concept_id: str = Field(min_length=1)


class TaxonomyVersionStatus(str, Enum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    PUBLISHED = "PUBLISHED"
    DEPRECATED = "DEPRECATED"
    DISCARDED = "DISCARDED"


class TaxonomyVersion(BaseDocument):
    version: str = Field(min_length=1)
    status: TaxonomyVersionStatus = TaxonomyVersionStatus.DRAFT
    fingerprint: str = Field(min_length=1)
    concept_count: int = Field(ge=0, strict=True)
    alias_count: int = Field(default=0, ge=0, strict=True)
    source_artifact: str | None = None
    source_hash: str | None = None
    runtime_hash: str | None = None
    validated_at: AwareDatetime | None = None
    operation_token: str | None = None
    published_at: AwareDatetime | None = None
    is_default: bool = False
    base_version: str | None = None
    created_by: str | None = None
    change_note: str | None = None
    draft_slot: bool = False
    clone_complete: bool = True
    mutation_complete: bool = True

    @model_validator(mode="after")
    def default_is_published(self):
        if self.is_default and self.status != TaxonomyVersionStatus.PUBLISHED:
            raise ValueError('Only PUBLISHED taxonomy can be default')
        if self.draft_slot and self.status not in (TaxonomyVersionStatus.DRAFT, TaxonomyVersionStatus.VALIDATED):
            raise ValueError('Only editable taxonomy may own the draft slot')
        return self

    class Settings(BaseDocument.Settings):
        name = "taxonomy_versions"
        indexes = [IndexModel([("version", ASCENDING)], unique=True, name="uq_taxonomy_version"),
                   IndexModel([("status", ASCENDING)], name="ix_taxonomy_status"),
                   IndexModel([('is_default', ASCENDING)], unique=True,
                       partialFilterExpression={'is_default': True}, name='uq_taxonomy_default'),
                   IndexModel([('draft_slot', ASCENDING)], unique=True,
                       partialFilterExpression={'draft_slot': True}, name='uq_taxonomy_draft')]


class TaxonomyConcept(BaseDocument):
    concept_id: str = Field(min_length=1)
    taxonomy_version: str = Field(min_length=1)
    entity_type: EntityType
    canonical: str = Field(min_length=1)
    # Supplied by the reviewed artifact and checked, never silently corrected.
    normalized_canonical: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)
    normalized_aliases: list[str] = Field(default_factory=list)
    group: str | None = None
    relations: list[TaxonomyRelation] = Field(default_factory=list)
    provenance: dict[str, JsonValue]
    review: dict[str, JsonValue]

    @model_validator(mode="after")
    def validate_lookup_key(self) -> "TaxonomyConcept":
        # Persisted-key invariant only, not the Phase 4 concept normalization service.
        expected = " ".join(normalize("NFKC", self.canonical).casefold().split())
        if not expected or self.normalized_canonical != expected:
            raise ValueError("normalized_canonical must follow NFKC, casefold, trim, collapse whitespace")
        aliases = [" ".join(normalize("NFKC", a).casefold().split()) for a in self.aliases]
        if self.normalized_aliases and self.normalized_aliases != aliases:
            raise ValueError("normalized_aliases do not match aliases")
        self.normalized_aliases = aliases
        return self

    class Settings(BaseDocument.Settings):
        name = "taxonomy_concepts"
        indexes = [
            IndexModel([("taxonomy_version", ASCENDING), ("concept_id", ASCENDING)], unique=True, name="uq_taxonomy_concept"),
            IndexModel([("taxonomy_version", ASCENDING), ("entity_type", ASCENDING), ("normalized_canonical", ASCENDING)], unique=True, name="uq_taxonomy_canonical"),
            IndexModel([("taxonomy_version", ASCENDING)], name="ix_taxonomy_version"),
            IndexModel([("entity_type", ASCENDING)], name="ix_taxonomy_entity_type"),
            IndexModel([("taxonomy_version", ASCENDING), ("group", ASCENDING)], name="ix_taxonomy_group"),
        ]

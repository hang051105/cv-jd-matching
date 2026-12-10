from typing import Literal

from pydantic import Field, model_validator

from app.domain.common import DomainModel
from app.models.taxonomy import TaxonomyRelation
from .workflow import NonBlank
from app.services.taxonomy_service import normalize_term


class DraftCreate(DomainModel):
    version: NonBlank
    base_version: NonBlank
    change_note: str = Field(default='', max_length=2000)


class ConceptEdit(DomainModel):
    entity_type: Literal['TECHNICAL_SKILL', 'SOFT_SKILL', 'ROLE', 'INDUSTRY', 'MAJOR', 'DEGREE', 'CERTIFICATION', 'LANGUAGE']
    canonical: NonBlank
    aliases: list[NonBlank] = Field(default_factory=list)
    group: NonBlank | None = None
    relations: list[TaxonomyRelation] = Field(default_factory=list)
    review_status: Literal['ACCEPT'] = 'ACCEPT'
    # Explicit attestation; meaning cannot be verified from spelling by software.
    same_meaning: bool = False

    @model_validator(mode='after')
    def distinct_aliases(self):
        seen = {normalize_term(self.canonical)}
        aliases = []
        for alias in self.aliases:
            key = normalize_term(alias)
            if key not in seen:
                aliases.append(alias)
                seen.add(key)
        self.aliases = aliases
        return self



class ConceptMerge(DomainModel):
    survivor_id: NonBlank
    removed_id: NonBlank
    equivalent_meaning_confirmed: bool


class ProposalReview(DomainModel):
    action: Literal['ACCEPT', 'MERGE', 'REJECT']
    version: NonBlank | None = None
    concept: ConceptEdit | None = None
    target_concept_id: NonBlank | None = None
    relations: list[TaxonomyRelation] = Field(default_factory=list)

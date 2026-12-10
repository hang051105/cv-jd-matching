from app.domain.entity import EntityType
from app.models.taxonomy import TaxonomyConcept, TaxonomyVersion, TaxonomyVersionStatus

from .base import InsertRepository


class TaxonomyNotPublishedError(ValueError):
    """A runtime pin must name an existing PUBLISHED taxonomy version."""


class TaxonomyRepository:
    async def require_published_version(self, version: str, *, session=None) -> TaxonomyVersion:
        record = await TaxonomyVersion.find_one({"version": version}, session=session)
        if record is None or record.status != TaxonomyVersionStatus.PUBLISHED:
            raise TaxonomyNotPublishedError(f"Taxonomy {version!r} is not PUBLISHED")
        return record

    async def get_taxonomy_version(self, version: str) -> TaxonomyVersion | None:
        return await TaxonomyVersion.find_one({"version": version})

    async def get_concept(self, taxonomy_version: str, concept_id: str) -> TaxonomyConcept | None:
        return await TaxonomyConcept.find_one({"taxonomy_version": taxonomy_version, "concept_id": concept_id})

    async def list_taxonomy_concepts(self, taxonomy_version: str, *, entity_type: EntityType | None = None,
                                     offset=0, limit=500) -> list[TaxonomyConcept]:
        query = {"taxonomy_version": taxonomy_version}
        if entity_type is not None:
            query["entity_type"] = entity_type.value
        return await InsertRepository(TaxonomyConcept)._list(query, offset=offset, limit=limit)

    # No write entry points: reviewed import validation/version publication is Phase 4.

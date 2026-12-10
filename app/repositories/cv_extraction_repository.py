from app.models.candidate import CVExtraction

from .base import InsertRepository, object_id


class CVExtractionRepository(InsertRepository[CVExtraction]):
    def __init__(self):
        super().__init__(CVExtraction)

    async def save_cv_extraction(self, extraction: CVExtraction, *, session=None) -> CVExtraction:
        # Insert only, despite the user-facing method name "save".
        return await self.insert(extraction, session=session)

    async def get_by_id(self, extraction_id) -> CVExtraction | None:
        return await self._get({"_id": object_id(extraction_id)})

    async def list_candidate_extractions(self, candidate_id, *, offset=0, limit=50) -> list[CVExtraction]:
        return await self._list({"candidate_id": object_id(candidate_id)}, offset=offset, limit=limit)

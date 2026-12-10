from app.models.candidate import Candidate
from app.models.base import utc_now
from pymongo import ReturnDocument

from .base import InsertRepository, mark_deleted, object_id


class CandidateRepository(InsertRepository[Candidate]):
    def __init__(self):
        super().__init__(Candidate)

    async def find_candidate_by_normalized_email(self, email: str, *, include_deleted=False) -> Candidate | None:
        query = {"normalized_email": email.strip().lower()}
        if not include_deleted:
            query["deleted_at"] = None
        return await self._get(query)

    async def get_by_id(self, candidate_id, *, include_deleted=False) -> Candidate | None:
        # Internal identity lookup. Recruiter access must go through an owned Application.
        query = {"_id": object_id(candidate_id)}
        if not include_deleted:
            query["deleted_at"] = None
        return await self._get(query)

    async def soft_delete(self, candidate_id) -> bool:
        return await mark_deleted(Candidate, {"_id": object_id(candidate_id)})

    async def restore_for_reapply(self, email: str, *, session=None) -> Candidate | None:
        """Restore the existing identity; never insert or overwrite contact data."""
        identity = {"normalized_email": email.strip().lower()}
        row = await Candidate.get_motor_collection().find_one_and_update(
            {**identity, "deleted_at": {"$ne": None}},
            {"$set": {"deleted_at": None, "updated_at": utc_now()}},
            return_document=ReturnDocument.AFTER, session=session,
        )
        if row is not None:
            return Candidate.model_validate(row)
        return await self._get({**identity, "deleted_at": None}, session=session)

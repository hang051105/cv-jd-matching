from app.models.scoring_config import ScoringConfig

from .base import InsertRepository, object_id
from .job_repository import JobRepository


class ScoringConfigRepository(InsertRepository[ScoringConfig]):
    def __init__(self):
        super().__init__(ScoringConfig)

    async def get_active_scoring_config(self, job_id, company_id) -> ScoringConfig | None:
        job = await JobRepository().get_job_by_id(job_id, company_id)
        if job is None:
            return None
        if job.active_scoring_config_id is not None:
            return await self._get({'_id': job.active_scoring_config_id, 'job_id': job.id})
        return await self._get({"job_id": object_id(job_id), "is_active": True})

    async def get_version(self, job_id, company_id, version: int) -> ScoringConfig | None:
        if await JobRepository().get_job_by_id(job_id, company_id) is None:
            return None
        return await self._get({"job_id": object_id(job_id), "version": version})

    # Activation + rescore orchestration is deliberately not implemented here.

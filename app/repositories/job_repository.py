from app.models.job import Job, JobVersion, JobVersionStatus

from .base import InsertRepository, mark_deleted, object_id
from .taxonomy_repository import TaxonomyRepository


class JobRepository(InsertRepository[Job]):
    def __init__(self):
        super().__init__(Job)

    async def get_job_by_id(self, job_id, company_id, *, session=None) -> Job | None:
        return await self._get({"_id": object_id(job_id), "company_id": object_id(company_id), "deleted_at": None}, session=session)

    async def list_company_jobs(self, company_id, *, offset=0, limit=50) -> list[Job]:
        return await self._list({"company_id": object_id(company_id), "deleted_at": None}, offset=offset, limit=limit)

    async def get_by_public_slug(self, slug: str) -> Job | None:
        # Lookup only. Public-apply eligibility must be checked by Phase 11.
        return await self._get({"public_slug": slug, "deleted_at": None})

    async def soft_delete(self, job_id, company_id, deleted_by, *, session=None) -> bool:
        return await mark_deleted(Job, {"_id": object_id(job_id), "company_id": object_id(company_id)}, deleted_by=deleted_by, session=session)


class JobVersionRepository(InsertRepository[JobVersion]):
    def __init__(self):
        super().__init__(JobVersion)

    async def insert(self, document: JobVersion, *, session=None) -> JobVersion:
        validated = JobVersion.model_validate(document.model_dump(by_alias=True))
        await TaxonomyRepository().require_published_version(validated.taxonomy_version, session=session)
        return await super().insert(validated, session=session)

    async def get_job_version(self, job_id, company_id, version_number: int) -> JobVersion | None:
        if await JobRepository().get_job_by_id(job_id, company_id) is None:
            return None
        return await self._get({"job_id": object_id(job_id), "version_number": version_number})

    async def get_active_job_version(self, job_id, company_id) -> JobVersion | None:
        job = await JobRepository().get_job_by_id(job_id, company_id)
        if job is None or job.active_version_id is None:
            return None
        version = await self._get({"_id": job.active_version_id, "job_id": job.id, "status": JobVersionStatus.PUBLISHED.value})
        if version is not None:
            await TaxonomyRepository().require_published_version(version.taxonomy_version)
        return version


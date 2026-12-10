from app.core.exceptions import require
from app.models.document import StoredDocument
from app.models.job import JobVersion
from app.models.company import Company
from .public_job_view import public_sections, public_metadata


class PublicJobService:
    def __init__(self, repository, jobs):
        self.repo, self.jobs = repository, jobs

    async def resolve(self, slug):
        job = await self.jobs.get_by_public_slug(slug)
        require(job is not None and job.deleted_at is None and job.status == 'OPEN' and job.active_version_id is not None,
            'JOB_NOT_AVAILABLE', 'Job is not accepting applications.', 404)
        version = await self.repo.get(JobVersion, job.active_version_id)
        require(version is not None and version.job_id == job.id and version.status == 'PUBLISHED',
            'JOB_NOT_AVAILABLE', 'Job is not accepting applications.', 404)
        return job, version

    async def get(self, slug):
        job, version = await self.resolve(slug)
        document = await self.repo.get(StoredDocument, version.source_document_id)
        require(document is not None and document.canonical_text is not None,
            'JOB_NOT_AVAILABLE', 'Job is not accepting applications.', 404)
        company = await self.repo.get(Company, job.company_id)
        return {'title': job.title, 'slug': job.public_slug, 'description': document.canonical_text,
            'company_name': company.name if company and company.deleted_at is None else None,
            'sections': public_sections(document, version), 'metadata': public_metadata(version)}

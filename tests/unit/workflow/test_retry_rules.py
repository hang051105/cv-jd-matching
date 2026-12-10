import asyncio

import pytest

from app.core.exceptions import WorkflowError
from app.models.application import ApplicationSubmission
from app.models.job import JobVersion
from app.services.processing.recovery import ProcessingRecovery
from .test_application_processing import setup, submit
from .test_job_lifecycle import setup as setup_jd

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_safe_cv_retry_succeeds_but_partial_processed_stale_and_cross_company_are_rejected(tmp_path):
    async def run():
        e = await setup(tmp_path); sub = await submit(e)
        service = ProcessingRecovery(e.repo, e.processor, None)
        failed = await e.repo.transition(sub, {}, {'processing_status':'FAILED'})
        retried = await service.retry_cv(e.actor, sub.id, 'FAILED')
        assert retried.processing_status == 'SUBMITTED' and retried.processing_error is None
        with pytest.raises(WorkflowError):
            await service.retry_cv(e.actor, sub.id, 'FAILED')
        await e.processor.process(sub.id)
        with pytest.raises(WorkflowError) as error:
            await service.retry_cv(e.actor, sub.id, 'PROCESSED')
        assert error.value.code == 'OFFLINE_RECOVERY_REQUIRED'
        later = await submit(e)
        await e.repo.transition(later, {}, {'processing_status':'PROCESSING'})
        with pytest.raises(WorkflowError):
            await service.retry_cv(e.actor, later.id, 'PROCESSING')
        assert (await e.repo.get(ApplicationSubmission, later.id)).processing_status == 'PROCESSING'
    asyncio.run(run())


def test_jd_failed_retry_preserves_source_and_cannot_retry_completed_interpretation(tmp_path):
    async def run():
        jobs, repo, actor, job, version = await setup_jd(tmp_path)
        service = ProcessingRecovery(repo, None, jobs)
        await repo.transition(version, {}, {'status':'EXTRACTION_FAILED'})
        retried = await service.retry_jd(actor, job.id, 1, 'EXTRACTION_FAILED')
        assert retried.raw_jd_text == version.raw_jd_text and retried.taxonomy_version == version.taxonomy_version
        await jobs.extract(retried.id)
        with pytest.raises(WorkflowError):
            await service.retry_jd(actor, job.id, 1, 'NEEDS_REVIEW')
        assert (await repo.get(JobVersion, version.id)).status == 'NEEDS_REVIEW'
    asyncio.run(run())

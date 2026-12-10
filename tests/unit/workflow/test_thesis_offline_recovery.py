import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import WorkflowError
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import CVExtraction
from app.models.job import Job, JobVersion
from app.services.processing.offline_recovery import OfflineRecovery
from .test_application_processing import setup, submit
from .test_job_lifecycle import setup as jd_setup, reviewed

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_resume_exact_stored_result_without_reextracting_or_rematching(tmp_path):
    async def run():
        e = await setup(tmp_path); sub = await submit(e)
        await e.processor.process(sub.id)
        processed = await e.repo.get(ApplicationSubmission, sub.id)
        result = await e.matching.get_active_matching_result(sub.id, e.version.id)
        app = await e.repo.get(Application, sub.application_id)
        await e.repo.transition(app, {}, {'current_submission_id':None})
        await e.repo.transition(processed, {}, {'processing_status':'FAILED'})
        await e.repo.transition(e.job, {}, {'ranking_ready':False})
        previous_matches = e.pipeline.matches
        recovery = OfflineRecovery(SimpleNamespace(processor=e.processor))
        done = await recovery.submission(sub.id, processed.cv_extraction_id, result.id, str(result.id), 'FAILED')
        assert done.processing_status == 'PROCESSED'
        assert (await e.repo.get(Application, app.id)).current_submission_id == sub.id
        assert (await e.repo.get(Job, e.job.id)).ranking_ready
        assert e.pipeline.matches == previous_matches
        assert len(await e.repo.find(CVExtraction, {})) == 1
        with pytest.raises(WorkflowError):
            await recovery.submission(sub.id, processed.cv_extraction_id, result.id, None, 'PROCESSED')
    asyncio.run(run())


def test_exact_lock_release_and_reset_only_when_no_artifacts(tmp_path):
    async def run():
        e = await setup(tmp_path); sub = await submit(e)
        recovery = OfflineRecovery(SimpleNamespace(processor=e.processor))
        await e.repo.transition(e.job, {}, {'workflow_token':'stopped-owner', 'ranking_ready':True})
        with pytest.raises(WorkflowError):
            await recovery.release_job(e.job.id, 'different-owner')
        assert (await e.repo.get(Job, e.job.id)).workflow_token == 'stopped-owner'
        await recovery.release_job(e.job.id, 'stopped-owner')
        assert not (await e.repo.get(Job, e.job.id)).ranking_ready
        await e.repo.transition(sub, {}, {'processing_status':'PROCESSING'})
        await recovery.reset_unwritten_submission(sub.id, 'PROCESSING')
        assert (await e.repo.get(ApplicationSubmission, sub.id)).processing_status == 'SUBMITTED'
        await e.processor.process(sub.id)
        processed = await e.repo.get(ApplicationSubmission, sub.id)
        await e.repo.transition(processed, {}, {'processing_status':'PROCESSING'})
        with pytest.raises(WorkflowError) as error:
            await recovery.reset_unwritten_submission(sub.id, 'PROCESSING')
        assert error.value.code == 'OFFLINE_RECOVERY_REQUIRED'
    asyncio.run(run())


def test_continue_interrupted_publication_revalidates_exact_target(tmp_path):
    async def run():
        jobs, repo, actor, job, old = await jd_setup(tmp_path)
        await reviewed(jobs, actor, job, old)
        await jobs.publish(actor, job.id, 1)
        target = await jobs.create_version(actor, job.id, 't1', raw_text='Python')
        await reviewed(jobs, actor, job, target)
        old = await repo.get(JobVersion, old.id)
        await repo.transition(old, {}, {'status':'SUPERSEDED'})
        rematch = AsyncMock()
        processor = SimpleNamespace(repo=repo, runtime=jobs.runtime, rematch_job=rematch)
        recovery = OfflineRecovery(SimpleNamespace(processor=processor))
        fixed = await recovery.publication(job.id, target.id, str(old.id))
        assert fixed.active_version_id == target.id and not fixed.ranking_ready
        assert (await repo.get(JobVersion, target.id)).status == 'PUBLISHED'
        assert (await repo.get(JobVersion, old.id)).status == 'SUPERSEDED'
        rematch.assert_awaited_once_with(job.id, target.id)
        with pytest.raises(WorkflowError):
            await recovery.publication(job.id, target.id, str(old.id))
    asyncio.run(run())

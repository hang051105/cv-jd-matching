"""Contention regressions: waiting never steals tokens or retries writes."""
import asyncio
import pytest
from app.core.exceptions import WorkflowError
from app.models.job import Job
from app.services.workflow.coordination import job_guard
from tests.unit.workflow.test_application_processing import setup, submit

pytestmark = pytest.mark.usefixtures('offline_documents')

def test_waiting_guard_cancellation_and_timeout_preserve_owner(tmp_path):
    async def run():
        env = await setup(tmp_path)
        async with job_guard(env.repo, env.job.id) as owner:
            async def wait():
                async with job_guard(env.repo, env.job.id, wait_timeout=None):
                    pytest.fail('Another owner still holds the guard')
            waiter = asyncio.create_task(wait())
            await asyncio.sleep(.03)
            assert not waiter.done()
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            with pytest.raises(WorkflowError) as failure:
                async with job_guard(env.repo, env.job.id, wait_timeout=.03):
                    pytest.fail('Timeout must not take over')
            assert failure.value.code == 'WORKFLOW_BUSY'
            current = await env.repo.get(Job, env.job.id)
            assert current.workflow_token == owner.workflow_token
            assert current.workflow_error is None
        assert (await env.repo.get(Job, env.job.id)).workflow_token is None
    asyncio.run(run())

def test_guard_does_not_retry_body_state_conflict(tmp_path):
    async def run():
        env = await setup(tmp_path)
        writes = 0
        with pytest.raises(WorkflowError):
            async with job_guard(env.repo, env.job.id, wait_timeout=None):
                writes += 1
                raise WorkflowError('STATE_CONFLICT', 'Body write conflict')
        assert writes == 1
        assert (await env.repo.get(Job, env.job.id)).workflow_token is None
    asyncio.run(run())

def test_concurrent_submissions_and_slow_finalization_all_complete_once(tmp_path):
    async def run():
        env = await setup(tmp_path)
        # Keep a real owner busy while submission requests arrive together.
        async with job_guard(env.repo, env.job.id):
            tasks = [asyncio.create_task(submit(env, f'CV {i}', f'cv{i}@example.test')) for i in range(6)]
            await asyncio.sleep(.03)
            assert all(not task.done() for task in tasks)
        submissions = await asyncio.wait_for(asyncio.gather(*tasks), 5)
        original = env.processor.promote_locked
        async def slow_finalize(*args):
            await asyncio.sleep(.04)
            return await original(*args)
        env.processor.promote_locked = slow_finalize
        await asyncio.wait_for(asyncio.gather(*(env.processor.process(s.id) for s in submissions)), 10)
        from app.models.application import Application, ApplicationSubmission
        from app.models.candidate import CVExtraction
        from app.models.matching_result import MatchingResult
        for sub in submissions:
            assert (await env.repo.get(ApplicationSubmission, sub.id)).processing_status == 'PROCESSED'
            assert (await env.repo.get(Application, sub.application_id)).current_submission_id == sub.id
        assert len(await env.repo.find(CVExtraction, {})) == 6
        assert len(await env.repo.find(MatchingResult, {})) == 6
        job = await env.repo.get(Job, env.job.id)
        assert job.ranking_ready and job.workflow_token is None and job.workflow_error is None
    asyncio.run(run())

import asyncio

import pytest

from app.models.application import ApplicationSubmission
from app.models.job import Job
from app.services.workflow.coordination import job_guard
from .test_application_processing import setup, submit

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_scoring_exception_retains_valid_current_until_successful_replacement(tmp_path):
    async def run():
        env = await setup(tmp_path)
        first = await submit(env)
        await env.processor.process(first.id)
        original = env.pipeline.score
        async def broken(*args, **kwargs):
            raise RuntimeError('technical scoring failure')
        env.pipeline.score = broken
        second = await submit(env)
        await env.processor.process(second.id)
        assert (await env.repo.get(ApplicationSubmission, second.id)).processing_status == 'FAILED'
        assert (await env.repo.get(Job, env.job.id)).ranking_ready
        assert (await env.matching.get_active_matching_result(first.id, env.version.id)).rank == 1
        async with job_guard(env.repo, env.job.id) as job:
            assert len(await env.scoring.rerank_locked(job, await env.repo.active_scoring(job.id))) == 1
        assert (await env.repo.get(Job, env.job.id)).ranking_ready
        env.pipeline.score = original
        replacement = await submit(env)
        await env.processor.process(replacement.id)
        assert (await env.repo.get(Job, env.job.id)).ranking_ready
        assert (await env.matching.get_active_matching_result(replacement.id, env.version.id)).rank == 1
    asyncio.run(run())

"""OPS-01..03: bounded offline faults; real Mongo acknowledgement remains NOT_VERIFIED."""
import asyncio
from types import SimpleNamespace
import pytest
from app.models.job import Job
from app.models.scoring_config import ScoringConfig
from app.services.processing.config_activation import repair_flags
from app.services.workflow.coordination import job_guard
from tests.unit.workflow.test_application_processing import setup, submit

pytestmark = pytest.mark.usefixtures('offline_documents')


def inject_once(repo, boundary, after):
    original = repo.transition
    fired = []
    async def transition(document, expected, values):
        hit = (boundary == 'pointer' and 'active_scoring_config_id' in values or
            boundary == 'deactivate' and isinstance(document, ScoringConfig) and values == {'is_active':False} or
            boundary == 'activate' and isinstance(document, ScoringConfig) and values == {'is_active':True})
        if hit and not fired:
            fired.append(True)
            if after:
                await original(document, expected, values)
            raise RuntimeError('synthetic uncertain acknowledgement' if after else 'synthetic pre-write fault')
        return await original(document, expected, values)
    repo.transition = transition
    return original, fired


@pytest.mark.parametrize('boundary', ['pointer','deactivate','activate'])
@pytest.mark.parametrize('after', [False,True])
def test_rescore_selection_never_disappears_across_activation_fault(tmp_path,boundary,after):
    async def run():
        e=await setup(tmp_path)
        sub=await submit(e);await e.processor.process(sub.id)
        old=await e.repo.active_scoring(e.job.id)
        historical=await e.matching.get_active_matching_result(sub.id,e.version.id)
        original,fired=inject_once(e.repo,boundary,after)
        with pytest.raises(RuntimeError):
            await e.scoring.update(e.actor,e.job.id)
        assert fired
        e.repo.transition=original
        active=await e.repo.active_scoring(e.job.id)
        job=await e.repo.get(Job,e.job.id)
        assert job.workflow_token is None and not job.ranking_ready
        assert active.id==old.id if boundary=='pointer' and not after else active.id!=old.id
        # Exact pointer repair is idempotent and never chooses the latest ID.
        if job.active_scoring_config_id:
            async with job_guard(e.repo,job.id) as locked:
                await repair_flags(e.repo,locked,active)
                await repair_flags(e.repo,locked,active)
            assert (await e.repo.active_scoring(job.id)).id==active.id
        assert await e.repo.get(type(historical),historical.id)==historical
    asyncio.run(run())


@pytest.mark.parametrize('boundary', ['pointer','deactivate','activate'])
@pytest.mark.parametrize('after',[False,True])
def test_publish_config_fault_retains_exact_publication_intent(tmp_path,boundary,after):
    from tests.unit.workflow.test_job_lifecycle import setup as job_setup, reviewed
    async def run():
        service,repo,actor,job,version=await job_setup(tmp_path)
        version=await reviewed(service,actor,job,version)
        old=await repo.active_scoring(job.id)
        old=await repo.transition(old,{}, {'importance_overrides':{'obsolete':'HIGH'}})
        original,fired=inject_once(repo,boundary,after)
        with pytest.raises(RuntimeError):
            await service.publish(actor,job.id,version.version_number)
        assert fired
        repo.transition=original
        active=await repo.active_scoring(job.id)
        fresh=await repo.get(Job,job.id)
        if boundary=='pointer' and not after:
            assert active.id==old.id and fresh.pending_publication_id is None
        else:
            assert active.id!=old.id and fresh.pending_publication_id==version.id
            assert fresh.active_version_id is None and not fresh.ranking_ready
            async with job_guard(repo,job.id) as locked:
                await repair_flags(repo,locked,active)
            assert (await repo.active_scoring(job.id)).id==active.id
    asyncio.run(run())

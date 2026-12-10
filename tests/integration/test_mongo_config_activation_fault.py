"""Opt-in isolated Mongo fault boundaries. Never falls back to application DB."""
import asyncio
import pytest
from beanie import PydanticObjectId
from app.models.job import Job
from app.models.scoring_config import ScoringConfig
from app.repositories.workflow_repository import WorkflowRepository
from app.services.workflow.coordination import job_guard
from app.services.processing.config_activation import activate_config, repair_flags
from tests.integration.test_persistence import isolated_db

pytestmark=pytest.mark.integration


@pytest.mark.parametrize('after',[False,True])
@pytest.mark.parametrize('boundary',['pointer','deactivate','activate'])
def test_exact_selection_survives_mongo_activation_fault(mongo_uri,after,boundary):
    async def run():
        async with isolated_db(mongo_uri):
            repo=WorkflowRepository()
            owner=PydanticObjectId()
            job=await repo.insert(Job(company_id=owner,created_by=owner,title='Synthetic',public_slug='synthetic'))
            old=await repo.insert(ScoringConfig(job_id=job.id,created_by=owner,version=1,is_active=True))
            proposed=await repo.insert(ScoringConfig(job_id=job.id,created_by=owner,version=2,is_active=False))
            original=repo.transition
            fired=[]
            async def transition(document,expected,values):
                hit=(boundary=='pointer' and 'active_scoring_config_id' in values or
                    boundary=='deactivate' and isinstance(document,ScoringConfig) and values=={'is_active':False} or
                    boundary=='activate' and isinstance(document,ScoringConfig) and values=={'is_active':True})
                if hit and not fired:
                    fired.append(True)
                    if after:await original(document,expected,values)
                    raise RuntimeError('synthetic activation acknowledgement fault')
                return await original(document,expected,values)
            repo.transition=transition
            with pytest.raises(RuntimeError):
                async with job_guard(repo,job.id) as locked:
                    await activate_config(repo,locked,old,proposed)
            repo.transition=original
            active=await repo.active_scoring(job.id)
            assert active.id==(old.id if boundary=='pointer' and not after else proposed.id)
            fresh=await repo.get(Job,job.id)
            if fresh.active_scoring_config_id:
                async with job_guard(repo,job.id) as locked:
                    await repair_flags(repo,locked,proposed)
                    await repair_flags(repo,locked,proposed)
                assert (await repo.active_scoring(job.id)).id==proposed.id
                assert len(await repo.find(ScoringConfig,{'job_id':job.id,'is_active':True}))==1
    asyncio.run(run())

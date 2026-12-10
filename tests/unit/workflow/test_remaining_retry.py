"""RETRY-01..05 actual pool projection -> strict DTO -> HTTP recovery contract."""
import asyncio
from types import SimpleNamespace
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.applications import router
from app.core.dependencies import actor, services
from app.core.exceptions import WorkflowError
from app.models.application import Application, ApplicationSubmission
from app.schemas.workflow import CVRetryRequest
from app.services.processing.recovery import ProcessingRecovery
from tests.unit.workflow.test_application_processing import setup, submit
from tests.unit.workflow.test_partial_ranking import queries, assert_counts

pytestmark = pytest.mark.usefixtures('offline_documents')

@pytest.mark.parametrize('persisted', ['SUBMITTED', 'FAILED'])
def test_retry01_03_actual_pool_status_is_accepted_by_real_api(tmp_path,persisted):
    async def run():
        e=await setup(tmp_path); sub=await submit(e)
        await e.repo.transition(sub,{}, {'processing_status':persisted})
        await e.repo.transition(e.job,{}, {'ranking_ready':True})
        view=await queries(e).ranking(e.actor,e.job.id); row=view['unranked'][0]
        assert row['state']==('PROCESSING' if persisted=='SUBMITTED' else 'FAILED')
        assert row['latest_submission_status']==persisted and row['action']=='RETRY'
        payload=CVRetryRequest(expected_status=row['latest_submission_status'])
        api=FastAPI();api.include_router(router)
        api.dependency_overrides[actor]=lambda:e.actor
        # Queue dispatch is recorded, not executed by TestClient background work.
        dispatched=[]
        async def enqueue(*args,**kwargs):dispatched.append((args,kwargs))
        container=SimpleNamespace(recovery=ProcessingRecovery(e.repo,e.processor,None),queue=SimpleNamespace(enqueue=enqueue))
        api.dependency_overrides[services]=lambda:container
        with TestClient(api) as client:
            response=client.post(f'/submissions/{row["latest_submission_id"]}/retry',json=payload.model_dump())
        assert response.status_code==202, response.text
        assert response.json()['status']=='SUBMITTED' and len(dispatched)==1
        if persisted=='SUBMITTED':
            with TestClient(api) as client:
                bad=client.post(f'/submissions/{sub.id}/retry',json={'expected_status':row['state']})
            assert bad.status_code==422
    asyncio.run(run())

@pytest.mark.parametrize('task', ['PENDING','RUNNING'])
def test_retry02_normal_task_waits_and_guard_rejects_click_race(tmp_path,task):
    async def run():
        e=await setup(tmp_path);sub=await submit(e)
        async def state(identifier):return task
        e.repo.processing_task_state=state
        await e.repo.transition(e.job,{}, {'ranking_ready':True})
        row=(await queries(e).ranking(e.actor,e.job.id))['unranked'][0]
        assert row['state']=='PROCESSING' and row['action'] is None
        with pytest.raises(WorkflowError) as exc:
            await ProcessingRecovery(e.repo,e.processor,None).retry_cv(e.actor,sub.id,'SUBMITTED')
        assert exc.value.code=='STATE_CONFLICT'
        assert (await e.repo.get(ApplicationSubmission,sub.id)).processing_status=='SUBMITTED'
    asyncio.run(run())

def test_retry04_claim_after_projection_is_conflict(tmp_path):
    async def run():
        e=await setup(tmp_path);sub=await submit(e)
        await e.repo.transition(e.job,{}, {'ranking_ready':True})
        row=(await queries(e).ranking(e.actor,e.job.id))['unranked'][0]
        await e.repo.transition(sub,{}, {'processing_status':'PROCESSING'})
        with pytest.raises(WorkflowError) as exc:
            await ProcessingRecovery(e.repo,e.processor,None).retry_cv(e.actor,sub.id,row['latest_submission_status'])
        assert exc.value.code=='STATE_CONFLICT'
        assert (await e.repo.get(ApplicationSubmission,sub.id)).processing_status=='PROCESSING'
    asyncio.run(run())

@pytest.mark.parametrize('field,value', [('finalization_pending',True),('cv_extraction_id','a'*24)])
def test_retry05_partial_state_is_recovery_not_retry(tmp_path,field,value):
    async def run():
        e=await setup(tmp_path);sub=await submit(e)
        await e.repo.transition(sub,{}, {'processing_status':'FAILED',field:value})
        await e.repo.transition(e.job,{}, {'ranking_ready':True})
        row=(await queries(e).ranking(e.actor,e.job.id))['unranked'][0]
        assert row['action']=='RECOVERY_REQUIRED'
        with pytest.raises(WorkflowError) as exc:
            await ProcessingRecovery(e.repo,e.processor,None).retry_cv(e.actor,sub.id,'FAILED')
        assert exc.value.code=='OFFLINE_RECOVERY_REQUIRED'
    asyncio.run(run())

def test_retry03_latest_failed_keeps_current_and_counts(tmp_path):
    async def run():
        e=await setup(tmp_path);old=await submit(e);await e.processor.process(old.id)
        latest=await submit(e);await e.repo.transition(latest,{}, {'processing_status':'FAILED'})
        view=await queries(e).ranking(e.actor,e.job.id)
        assert_counts(view,1,1,0,1)
        row=view['latest_issues'][0]
        assert row['latest_submission_status']=='FAILED' and row['current_submission_id']==str(old.id)
        await ProcessingRecovery(e.repo,e.processor,None).retry_cv(e.actor,latest.id,'FAILED')
        assert (await e.repo.get(Application,old.application_id)).current_submission_id==old.id
    asyncio.run(run())

def test_keep01_lower_bound_deleted_latest_issue_combined_counts(tmp_path):
    async def run():
        from app.services.workflow.access import Actor
        e=await setup(tmp_path)
        current=await submit(e,'Kept','kept@example.test');await e.processor.process(current.id)
        result=await e.matching.get_active_matching_result(current.id,e.version.id)
        snapshot=dict(result.scoring_snapshot)
        units=[dict(unit) for unit in snapshot['requirement_scores']]
        units[0]['inputs']={**units[0].get('inputs',{}),'evidence_lower_bound':True}
        snapshot['requirement_scores']=units
        await e.repo.transition(result,{}, {'scoring_snapshot':snapshot})
        latest=await submit(e,'Latest','kept@example.test')
        await e.repo.transition(latest,{}, {'processing_status':'FAILED'})
        waiting=await submit(e,'Waiting','waiting@example.test')
        deleted=await submit(e,'Deleted','deleted@example.test');await e.processor.process(deleted.id)
        from app.models.base import utc_now
        application=await e.repo.get(Application,deleted.application_id)
        await e.repo.transition(application,{}, {'deleted_at':utc_now()})
        view=await queries(e).ranking(e.actor,e.job.id)
        assert_counts(view,2,1,1,1)
        assert view['counts']['by_state']=={'PROCESSING':1}
        assert view['ranked'][0]['evidence_lower_bound'] is True
        assert view['latest_issues'][0]['latest_submission_id']==str(latest.id)
        assert view['unranked'][0]['latest_submission_id']==str(waiting.id)
        assert str(deleted.application_id) not in {r['application_id'] for r in view['ranked']+view['unranked']}
        with pytest.raises(WorkflowError) as exc:
            await queries(e).ranking(Actor('a'*24,'RECRUITER','b'*24),e.job.id)
        assert exc.value.status_code==403
    asyncio.run(run())

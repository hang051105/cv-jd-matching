import asyncio

import pytest

from app.models.application import Application, ApplicationSubmission
from app.models.job import Job
from app.models.scoring_config import ScoringConfig
from .test_api_workflows import fixture
from .test_application_processing import submit

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_list_and_detail_hide_stale_rank_and_context_scores(tmp_path,monkeypatch):
    e,client=fixture(tmp_path)
    sub=asyncio.run(submit(e));asyncio.run(e.processor.process(sub.id))
    app=asyncio.run(e.repo.get(Application,sub.application_id))
    result=asyncio.run(e.matching.get_active_matching_result(sub.id,e.version.id))
    class Cursor:
        def sort(self,*_):return self
        def skip(self,*_):return self
        def limit(self,*_):return self
        async def to_list(self, **kwargs):return [app.model_dump(by_alias=True) | {'job': (await e.repo.get(Job,e.job.id)).model_dump(by_alias=True)}]
    monkeypatch.setattr(Application,'get_motor_collection',classmethod(lambda cls:type('Collection',(),{'aggregate':lambda self,pipeline:Cursor()})()))
    headers={'Authorization':'Bearer recruiter'}
    with client:
        assert client.get('/applications',headers=headers).json()[0]['rank']==1
        job=asyncio.run(e.repo.get(Job,e.job.id))
        asyncio.run(e.repo.transition(job,{}, {'ranking_ready':False}))
        listed=client.get('/applications',headers=headers).json()[0]
        assert listed['rank'] is None
        detail=client.get(f'/jobs/{e.job.id}/applications/{app.id}',headers=headers).json()
        assert detail['matching']['rank'] is None
        assert 'RANKING_NOT_READY' in detail['diagnostics']
        assert client.get(f'/jobs/{e.job.id}/ranking',headers=headers).json()['status']=='UNAVAILABLE'
        # Activate a newer context without overwriting historical result.
        config=asyncio.run(e.repo.active_scoring(e.job.id))
        asyncio.run(e.repo.transition(config,{}, {'is_active':False}))
        asyncio.run(e.repo.insert(ScoringConfig(job_id=e.job.id,created_by=e.actor.id,version=2,is_active=True)))
        assert client.get('/applications',headers=headers).json()[0]['final_score'] is None
        detail=client.get(f'/jobs/{e.job.id}/applications/{app.id}',headers=headers).json()
        assert detail['matching'] is None
        after=asyncio.run(e.matching.get_active_matching_result(sub.id,e.version.id))
        assert after.model_dump()==result.model_dump()
        # Restore context and complete ranking; values become visible again.
        newer=asyncio.run(e.repo.active_scoring(e.job.id))
        asyncio.run(e.repo.transition(newer,{}, {'is_active':False}))
        asyncio.run(e.repo.transition(config,{}, {'is_active':True}))
        asyncio.run(e.repo.transition(job,{}, {'ranking_ready':True}))
        assert client.get('/applications',headers=headers).json()[0]['rank']==1
    

"""Independent RANK-07/08/10 review probes; synthetic repository, no Mongo."""
import asyncio
import pytest
from beanie import PydanticObjectId
from app.models.job import Job, JobVersion
from app.models.application import ApplicationSubmission
from tests.unit.workflow.test_application_processing import setup, submit
from tests.unit.workflow.test_partial_ranking import queries

pytestmark = pytest.mark.usefixtures('offline_documents')


@pytest.mark.parametrize('field', ['application_id', 'submission_id', 'cv_extraction_id'])
def test_cross_scope_result_never_ranks(tmp_path, monkeypatch, field):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e); await e.processor.process(sub.id)
        row = await e.matching.get_active_matching_result(sub.id,e.version.id)
        row = row.model_copy(update={field:PydanticObjectId()})
        async def corrupt(*args):
            return row
        monkeypatch.setattr(e.matching,'get_active_matching_result',corrupt)
        view = await queries(e).ranking(e.actor,e.job.id)
        assert view['ranked'] == []
        assert view['counts']['unranked'] == 1
        assert view['unranked'][0]['state'] == 'RECOVERY_REQUIRED'
    asyncio.run(run())


def test_rematch_candidate_failure_keeps_other_current_results_available(tmp_path, monkeypatch):
    async def run():
        e=await setup(tmp_path)
        subs=[]
        for name in ['A','B','C']:
            sub=await submit(e,name,name.lower()+'@example.test')
            await e.processor.process(sub.id); subs.append(sub)
        version=await e.repo.insert(JobVersion(**(e.version.model_dump(exclude={'id'})|{'version_number':2})))
        await e.repo.transition(e.job,{}, {'active_version_id':version.id})
        original=e.processor.build_result
        async def build(app,sub,*args,**kwargs):
            if sub.id == subs[1].id:
                raise ValueError('candidate-specific synthetic error')
            return await original(app,sub,*args,**kwargs)
        monkeypatch.setattr(e.processor,'build_result',build)
        await e.processor.rematch_job(e.job.id,version.id)
        job=await e.repo.get(Job,e.job.id)
        assert job.ranking_ready
        view=await queries(e).ranking(e.actor,e.job.id)
        assert view['status']=='PARTIAL'
        assert {r['candidate_name'] for r in view['ranked']} == {'A','C'}
        assert view['counts']['unranked']==1
        assert len(view['unranked'])==1
    asyncio.run(run())


def test_successful_resubmission_clears_previous_application_result_issue(tmp_path):
    from app.models.application import Application
    async def run():
        e=await setup(tmp_path)
        first=await submit(e);await e.processor.process(first.id)
        app=await e.repo.get(Application,first.application_id)
        await e.repo.transition(app,{}, {'result_error':{'stage':'REMATCH','code':'REMATCH_FAILED','message':'Synthetic'}})
        view=await queries(e).ranking(e.actor,e.job.id)
        assert view['status']=='PARTIAL' and view['counts']['ranked_with_latest_issue']==1
        latest=await submit(e);await e.processor.process(latest.id)
        view=await queries(e).ranking(e.actor,e.job.id)
        assert view['status']=='COMPLETE' and view['counts']['ranked_with_latest_issue']==0
        assert (await e.repo.get(Application,app.id)).result_error is None
    asyncio.run(run())


def test_missing_historical_scorer_version_is_not_relabelled_from_model_default(tmp_path):
    async def run():
        e=await setup(tmp_path)
        sub=await submit(e);await e.processor.process(sub.id)
        row=await e.matching.get_active_matching_result(sub.id,e.version.id)
        snapshot=dict(row.scoring_snapshot);snapshot.pop('scorer_version')
        await e.repo.transition(row,{}, {'scoring_snapshot':snapshot})
        view=await queries(e).ranking(e.actor,e.job.id)
        assert not view['ranked'] and view['unranked'][0]['state']=='RECOVERY_REQUIRED'
        assert 'scorer_version' not in (await e.matching.get_active_matching_result(sub.id,e.version.id)).scoring_snapshot
    asyncio.run(run())


def test_taxonomy_upgrade_uses_explicit_new_target_and_isolates_candidate_failure(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from app.services.processing.normalization import NormalizationSnapshots
    from tests.unit.workflow.test_normalization_snapshots import StoredCollection
    async def run():
        e=await setup(tmp_path)
        subs=[]
        for name in ['A','B','C']:
            sub=await submit(e,name,name.lower()+'@example.test')
            await e.processor.process(sub.id);subs.append(sub)
        async def taxonomy(version):return SimpleNamespace(lookup=lambda *a:None)
        e.processor.runtime.taxonomy=taxonomy
        e.processor.normalizations=NormalizationSnapshots({'normalization_snapshots':StoredCollection()},e.processor.runtime)
        original=e.processor.build_result
        async def build(app,sub,*args,**kwargs):
            if sub.id==subs[1].id:raise ValueError('synthetic candidate-specific update error')
            return await original(app,sub,*args,**kwargs)
        monkeypatch.setattr(e.processor,'build_result',build)
        await e.processor.recompute_taxonomy(e.actor,e.job.id,'t2')
        view=await queries(e).ranking(e.actor,e.job.id)
        assert view['status']=='PARTIAL' and view['context']['taxonomy_version']=='t2'
        assert {r['candidate_name'] for r in view['ranked']}=={'A','C'}
        assert view['counts']['ranked']==2 and view['counts']['unranked']==1
        assert view['unranked'][0]['result_issue']=='INCOMPATIBLE'
    asyncio.run(run())

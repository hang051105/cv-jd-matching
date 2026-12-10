"""RANK-01..12: offline real workflow DTOs, synthetic persistence (not Mongo)."""
import asyncio
from types import SimpleNamespace
import pytest
from app.models.application import Application, ApplicationSubmission
from app.models.job import Job
from app.services.applications.queries import ApplicationQueries
from app.services.workflow.coordination import job_guard
from tests.unit.workflow.test_application_processing import setup, submit

pytestmark = pytest.mark.usefixtures('offline_documents')


def queries(e):
    return ApplicationQueries(e.repo, e.matching, e.processor.storage, runtime=e.pipeline.runtime)


def assert_counts(view, total, ranked, pending, issues=0):
    assert view['counts'] == dict(total=total, ranked=ranked, unranked=pending,
        ranked_with_latest_issue=issues, by_state=view['counts']['by_state'])
    assert total == ranked+pending
    assert sum(view['counts']['by_state'].values()) == pending
    assert all('rank' not in row and 'final_score' not in row for row in view['unranked'])


def test_a_success_b_failure_c_success_then_b_recovers(tmp_path):
    async def run():
        e = await setup(tmp_path)
        a = await submit(e, 'A', 'a@example.test'); await e.processor.process(a.id)
        b = await submit(e, 'B', 'b@example.test')
        e.pipeline.fail = True; await e.processor.process(b.id); e.pipeline.fail = False
        view = await queries(e).ranking(e.actor, e.job.id)
        assert view['status'] == 'PARTIAL'; assert_counts(view,2,1,1)
        assert view['ranked'][0]['candidate_name'] == 'A'
        c = await submit(e, 'C', 'c@example.test'); await e.processor.process(c.id)
        view = await queries(e).ranking(e.actor, e.job.id)
        assert_counts(view,3,2,1)
        assert [row['rank'] for row in view['ranked']] == [1,1]
        # A new accepted resubmission is an authorized recovery path; don't reset artifacts.
        recovered = await submit(e, 'B', 'b@example.test'); await e.processor.process(recovered.id)
        view = await queries(e).ranking(e.actor, e.job.id)
        assert_counts(view,3,3,0); assert view['status'] == 'COMPLETE'
        assert len({r['application_id'] for r in view['ranked']}) == 3
    asyncio.run(run())


@pytest.mark.parametrize('latest_state', ['FAILED','PROCESSING'])
def test_old_valid_current_survives_latest_issue_without_double_count(tmp_path, latest_state):
    async def run():
        e = await setup(tmp_path)
        first = await submit(e, 'Current'); await e.processor.process(first.id)
        latest = await submit(e, 'Latest')
        await e.repo.transition(latest, {}, {'processing_status':latest_state})
        view = await queries(e).ranking(e.actor,e.job.id)
        assert_counts(view,1,1,0,1); assert view['status']=='PARTIAL'
        assert view['ranked'][0]['current_submission_id']==str(first.id)
        assert view['ranked'][0]['latest_version']==2
        assert len(view['latest_issues'])==1
    asyncio.run(run())


@pytest.mark.parametrize('state', ['FAILED','PROCESSING','NEEDS_RESUBMISSION'])
def test_all_unranked_and_interrupted_initial_application_not_counted(tmp_path,state):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        await e.repo.transition(sub, {}, {'processing_status':state})
        # Interrupted application with no accepted submission is outside the pool.
        await e.repo.insert(Application(job_id=e.job.id,candidate_id='a'*24))
        await e.repo.transition(e.job, {}, {'ranking_ready': True})
        view = await queries(e).ranking(e.actor,e.job.id)
        assert_counts(view,1,0,1); assert view['status']=='PARTIAL'
        assert view['unranked'][0]['state']==state
    asyncio.run(run())


@pytest.mark.parametrize('field,value', [('cv_extractor_version','legacy'),('matcher_version','legacy'),
    ('scorer_version','legacy'),('runtime_resolution_policy','legacy'),('taxonomy_version','legacy'),
    ('language_conversion_version','legacy')])
def test_target_context_rejects_mismatch_without_majority_selection(tmp_path,field,value):
    async def run():
        e=await setup(tmp_path)
        first=await submit(e);await e.processor.process(first.id)
        result=await e.matching.get_active_matching_result(first.id,e.version.id)
        snapshot=dict(result.scoring_snapshot);snapshot[field]=value
        changes={'scoring_snapshot':snapshot}
        if hasattr(result,field):
            changes[field]=value
            matching=dict(result.matching_snapshot);matching[field]=value;changes['matching_snapshot']=matching
        if field=='cv_extractor_version':
            from app.models.candidate import CVExtraction
            source=await e.repo.get(CVExtraction,result.cv_extraction_id)
            legacy=await e.repo.insert(source.model_copy(update={'id':None,'extractor_version':value}))
            current=await e.repo.get(ApplicationSubmission,first.id)
            await e.repo.transition(current,{}, {'cv_extraction_id':legacy.id})
            changes['cv_extraction_id']=legacy.id
        await e.repo.transition(result,{},changes)
        view=await queries(e).ranking(e.actor,e.job.id)
        assert_counts(view,1,0,1)
        assert view['unranked'][0]['state']=='INCOMPATIBLE'
        assert result.scoring_snapshot[field]!=value # source object untouched
    asyncio.run(run())


def test_locked_read_and_company_isolation(tmp_path):
    async def run():
        from app.core.exceptions import WorkflowError
        from app.services.workflow.access import Actor
        e=await setup(tmp_path)
        first=await submit(e);await e.processor.process(first.id)
        async with job_guard(e.repo,e.job.id):
            view=await queries(e).ranking(e.actor,e.job.id)
            assert view['status']=='UPDATING' and view['ranked']==[]
        with pytest.raises(WorkflowError):
            await queries(e).ranking(Actor('a'*24,'RECRUITER','b'*24),e.job.id)
    asyncio.run(run())


def test_counts_cover_more_than_one_repository_page(tmp_path):
    async def run():
        from beanie import PydanticObjectId
        e=await setup(tmp_path)
        first=await submit(e)
        for i in range(104):
            app=await e.repo.insert(Application(job_id=e.job.id,candidate_id=PydanticObjectId()))
            await e.repo.insert(first.model_copy(update={'id':None,'application_id':app.id,
                'submitted_profile':first.submitted_profile.model_copy(update={'full_name':f'Synthetic {i}'})}))
        await e.repo.transition(e.job,{}, {'ranking_ready':True})
        view=await queries(e).ranking(e.actor,e.job.id)
        assert_counts(view,105,0,105)
        assert view['counts']['by_state']=={'PROCESSING':105}
    asyncio.run(run())


def test_latest_failure_cannot_rescue_current_from_outdated_config(tmp_path):
    async def run():
        from app.models.scoring_config import ScoringConfig
        e=await setup(tmp_path)
        first=await submit(e);await e.processor.process(first.id)
        latest=await submit(e)
        await e.repo.transition(latest,{}, {'processing_status':'FAILED'})
        old=await e.repo.active_scoring(e.job.id)
        await e.repo.transition(old,{}, {'is_active':False})
        await e.repo.insert(ScoringConfig(job_id=e.job.id,created_by=e.actor.id,version=2,is_active=True))
        view=await queries(e).ranking(e.actor,e.job.id)
        assert_counts(view,1,0,1)
        assert view['unranked'][0]['state']=='FAILED'
        assert view['unranked'][0]['result_issue']=='INCOMPATIBLE'
    asyncio.run(run())


def test_orphan_extraction_without_submission_pointer_disables_retry(tmp_path):
    async def run():
        from app.models.candidate import CVExtraction
        from app.services.cv_extractor.structure import EXTRACTOR_VERSION
        e=await setup(tmp_path)
        sub=await submit(e)
        app=await e.repo.get(Application,sub.application_id)
        await e.repo.insert(CVExtraction(document_id=sub.cv_document_id,candidate_id=app.candidate_id,
            taxonomy_version='t1',extractor_version=EXTRACTOR_VERSION))
        await e.repo.transition(sub,{}, {'processing_status':'FAILED'})
        await e.repo.transition(e.job,{}, {'ranking_ready':True})
        view=await queries(e).ranking(e.actor,e.job.id)
        assert view['unranked'][0]['action']=='RECOVERY_REQUIRED'
    asyncio.run(run())

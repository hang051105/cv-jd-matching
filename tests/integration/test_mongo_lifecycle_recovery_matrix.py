"""Actual isolated Mongo pagination/history, lifecycle races and SIGKILL recovery.

Activation-intent cases are separate from full JobVersion publication and
mid-candidate rescore commits. No exception simulates the hard process exit.
"""
import asyncio
from copy import deepcopy
import json
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from beanie import PydanticObjectId

from app.core.exceptions import WorkflowError
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import CVExtraction
from app.models.job import Job
from app.models.scoring_config import ScoringConfig
from app.repositories.workflow_repository import WorkflowRepository
from app.services.ranking.pool import all_rows, project_pool
from app.services.processing.normalization import NormalizationSnapshots
from app.services.taxonomy_normalization import NORMALIZATION_VERSION
from app.services.workflow.coordination import job_guard
from tests.integration.test_persistence import isolated_db
from tests.unit.workflow.test_semantic_mapping_normalization import mention
from tests.unit.test_taxonomy_normalization import Repository, concept
from app.services.taxonomy_service import TaxonomyService
from app.domain.entity import CandidateMention

pytestmark = pytest.mark.integration


async def confirmed_second_version(client, headers, job):
    url = '/jobs/'+job['id']+'/versions'
    response = await client.post(url, headers=headers,
        json={'raw_jd_text':'Python and (Docker or SQL)', 'taxonomy_version':'99.0.0','input_context':'REQUIREMENTS'})
    assert response.status_code == 202, response.text
    value = (await client.get(url+'/2', headers=headers)).json()
    response = await client.post(url+'/2/confirm', headers=headers, json={'expected_revision':value['content_revision']})
    assert response.status_code == 200, response.text
    return response.json()


async def kill_at_boundary(options):
    process = worker(options)
    try:
        process.stdin.write(json.dumps(options, default=str)); process.stdin.close()
        marker = __import__('pathlib').Path(options['marker'])
        deadline = time.monotonic() + 30
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            await asyncio.sleep(.025)
        assert marker.exists(), process.stderr.read() if process.poll() is not None else 'Worker startup deadline exceeded'
        process.kill()
        await asyncio.to_thread(process.wait, 10)
        assert process.returncode != 0
    finally:
        if process.poll() is None:
            process.kill(); process.wait(timeout=10)


@pytest.mark.parametrize('boundary', ['supersede_version', 'publish_version', 'publish_pointer'])
@pytest.mark.parametrize('after', [False, True])
def test_real_full_publication_kill_and_exact_id_restart(mongo_uri, tmp_path, boundary, after):
    import httpx
    from bson import ObjectId
    from app.api.application import create_http_app
    from app.models.job import JobVersion
    from app.models.user import User
    from tests.integration.test_workflow_e2e_mongo_http import seed_runtime, login, publish, apply, ranking

    async def run():
        async with isolated_db(mongo_uri) as db:
            container = await seed_runtime(db, tmp_path, mongo_uri)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_http_app(container)), base_url='http://test') as client:
                headers = await login(client)
                job = await publish(client, headers, 'Synthetic Publication Crash')
                await apply(client, job, 'BeforePublication')
                target = await confirmed_second_version(client, headers, job)
                actor = await User.find_one({'email':'recruiter@example.test'})
                before = await Job.get(ObjectId(job['id']))
                options = dict(action='publish', uri=mongo_uri, database=db.name, job=job['id'], actor=str(actor.id),
                    uploads=str(tmp_path), target=target['id'], boundary=boundary, after=after, marker=str(tmp_path/'publish-boundary'))
                await kill_at_boundary(options)
                fresh = await Job.get(before.id)
                assert fresh.workflow_token
                response = await client.get('/jobs/'+job['id']+'/ranking',headers=headers)
                assert response.status_code == 200, response.text
                assert response.json()['status'] == 'UPDATING', response.text
                assert response.json()['ranked'] == [], 'Unfinished publication must not expose stale ranks'
                restart = dict(options, action='recover_publication', token=fresh.workflow_token,
                    expected_old=str(fresh.active_version_id) if fresh.active_version_id else None)
                result = await asyncio.to_thread(subprocess.run,
                    [sys.executable,'-B','-m','scripts.activation_fault_probe_worker'], input=json.dumps(restart),
                    text=True,capture_output=True,timeout=45)
                assert result.returncode == 0, result.stderr
                final = await Job.get(before.id)
                assert str(final.active_version_id) == target['id'] and final.workflow_token is None
                assert final.pending_publication_id is None
                published = await JobVersion.find({'job_id':before.id, 'status':'PUBLISHED'}).to_list()
                assert [str(value.id) for value in published] == [target['id']]
                assert (await JobVersion.get(before.active_version_id)).status == 'SUPERSEDED'
                await ranking(client,headers,job,1,1)
    asyncio.run(run())


def test_actual_http_apply_rescore_publish_read_race_converges(mongo_uri, tmp_path):
    import httpx
    from bson import ObjectId
    from app.api.application import create_http_app
    from tests.integration.test_workflow_e2e_mongo_http import seed_runtime, login, publish, apply
    from scripts.real_runtime_smoke import pdf_bytes

    async def run():
        async with isolated_db(mongo_uri) as db:
            container = await seed_runtime(db, tmp_path, mongo_uri)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_http_app(container)), base_url='http://test') as client:
                headers = await login(client)
                job = await publish(client, headers, 'Synthetic Concurrent Lifecycle')
                await apply(client, job, 'Existing')
                target = await confirmed_second_version(client, headers, job)
                start = asyncio.Event()
                async def operation(kind):
                    await start.wait()
                    if kind == 'apply':
                        return await client.post('/public/jobs/'+job['public_slug']+'/apply',
                            data=dict(full_name='Concurrent',email='concurrent@example.test',phone='0',address='Synthetic'),
                            files={'cv':('synthetic.pdf',pdf_bytes('Work Experience\nBackend Developer\n2020 - 2022\nTech stack: Python, Docker\nBuilt backend services and reliable applications.'),'application/pdf')})
                    if kind == 'rescore':
                        return await client.patch('/jobs/'+job['id']+'/importance',headers=headers,json={'importance_overrides':{}})
                    return await client.post('/jobs/'+job['id']+'/versions/2/publish',headers=headers)
                observed = []
                async def reads():
                    await start.wait()
                    for _ in range(20):
                        response = await client.get('/jobs/'+job['id']+'/ranking',headers=headers)
                        assert response.status_code == 200, response.text
                        value = response.json(); observed.append(value['status'])
                        assert value['counts']['total'] == value['counts']['ranked'] + value['counts']['unranked']
                        if value['status'] in ('UPDATING','UNAVAILABLE'):
                            assert value['ranked'] == []
                        else:
                            assert value['status'] in ('COMPLETE','PARTIAL')
                            assert len(value['ranked']) == value['counts']['ranked']
                            assert all(row['final_score'] is not None for row in value['ranked'])
                        await asyncio.sleep(.005)
                tasks = [asyncio.create_task(operation(kind)) for kind in ('apply','rescore','publish')]
                reader = asyncio.create_task(reads())
                start.set()
                responses = await asyncio.gather(*tasks)
                await reader
                for kind, response in zip(('apply','rescore','publish'),responses):
                    assert response.status_code in ((202,409) if kind=='apply' else (200,409)), (kind,response.status_code,response.text)
                # Conflicting writes are retried only after earlier writers stop.
                if responses[2].status_code == 409:
                    response = await client.post('/jobs/'+job['id']+'/versions/2/publish',headers=headers)
                    assert response.status_code == 200, response.text
                response = await client.patch('/jobs/'+job['id']+'/importance',headers=headers,json={'importance_overrides':{}})
                assert response.status_code == 200, response.text
                final_job = await Job.get(ObjectId(job['id']))
                assert str(final_job.active_version_id) == target['id'] and final_job.workflow_token is None
                await container.processor.rematch_job(final_job.id, final_job.active_version_id)
                final = (await client.get('/jobs/'+job['id']+'/ranking',headers=headers)).json()
                total = await Application.find({'job_id':final_job.id,'deleted_at':None}).count()
                assert final['counts']['total'] == total
                assert final['status'] == 'COMPLETE', final
                assert final['counts']['ranked'] == total and final['counts']['unranked'] == 0
                # Production uses competition ranks; identical candidates share
                # rank rather than receiving an arbitrary identity tie-break.
                ranks = [row['rank'] for row in final['ranked']]
                assert ranks == sorted(ranks) and ranks[0] == 1
                assert all(1 <= value <= total for value in ranks)
                assert len({row['application_id'] for row in final['ranked']}) == total
                assert final['context']['job_version_id'] == target['id']
                assert observed
    asyncio.run(run())


@pytest.mark.parametrize('after', [False, True])
def test_real_rescore_kill_mid_candidate_persistence_restart(mongo_uri,tmp_path,after):
    import httpx
    from bson import ObjectId
    from app.api.application import create_http_app
    from app.models.user import User
    from app.models.matching_result import MatchingResult
    from tests.integration.test_workflow_e2e_mongo_http import seed_runtime, login, publish, apply, ranking

    async def run():
        async with isolated_db(mongo_uri) as db:
            container = await seed_runtime(db,tmp_path,mongo_uri)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_http_app(container)),base_url='http://test') as client:
                headers = await login(client)
                job = await publish(client,headers,'Synthetic Rescore Crash')
                await apply(client,job,'First'); await apply(client,job,'Second')
                actor = await User.find_one({'email':'recruiter@example.test'})
                prior = await container.processor.repo.active_scoring(ObjectId(job['id']))
                before = {str(row.id):row.model_dump(mode='json') for row in await MatchingResult.find({'is_active':True}).to_list()}
                options = dict(action='rescore_full',uri=mongo_uri,database=db.name,job=job['id'],actor=str(actor.id),
                    uploads=str(tmp_path),boundary='persist_score',after=after,marker=str(tmp_path/'rescore-boundary'))
                await kill_at_boundary(options)
                fresh = await Job.get(ObjectId(job['id']))
                selected = await container.processor.repo.active_scoring(fresh.id)
                assert selected.id != prior.id and fresh.workflow_token
                view = (await client.get('/jobs/'+job['id']+'/ranking',headers=headers)).json()
                assert view['status']=='UPDATING' and view['ranked']==[]
                restart = dict(options,action='recover_scoring_full',target=str(selected.id),token=fresh.workflow_token)
                recovered = await asyncio.to_thread(subprocess.run,[sys.executable,'-B','-m','scripts.activation_fault_probe_worker'],
                    input=json.dumps(restart),text=True,capture_output=True,timeout=45)
                assert recovered.returncode == 0,recovered.stderr
                await ranking(client,headers,job,2,2)
                current = await MatchingResult.find({'is_active':True}).to_list()
                assert len(current)==2 and all(row.active_scoring_config_version==selected.version for row in current)
                # Prior observations survive either as immutable inactive result
                # snapshots or in the versioned scoring_history of reused rows.
                for identity, old in before.items():
                    stored = await MatchingResult.get(ObjectId(identity))
                    assert stored is not None
                    if not stored.is_active:
                        assert stored.cv_extractor_version==old['cv_extractor_version']
                    else:
                        assert stored.scoring_history
    asyncio.run(run())


def worker(options):
    return subprocess.Popen([sys.executable, '-B', '-m', 'scripts.activation_fault_probe_worker'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


@pytest.mark.parametrize('mode', ['rescore', 'publication'])
@pytest.mark.parametrize('boundary', ['pointer', 'deactivate', 'activate'])
@pytest.mark.parametrize('after', [False, True])
def test_actual_kill_and_fresh_process_config_recovery(mongo_uri, tmp_path, mode, boundary, after):
    async def run():
        async with isolated_db(mongo_uri) as db:
            repo = WorkflowRepository()
            owner = PydanticObjectId()
            job = await Job(company_id=owner, created_by=owner, title='Synthetic crash probe', public_slug='crash').insert()
            old = await ScoringConfig(job_id=job.id, created_by=owner, version=1, is_active=True).insert()
            target = await ScoringConfig(job_id=job.id, created_by=owner, version=2, is_active=False).insert()
            publication = PydanticObjectId() if mode == 'publication' else None
            marker = tmp_path / 'committed-boundary'
            options = dict(action='activate', uri=mongo_uri, database=db.name, job=str(job.id), old=str(old.id),
                target=str(target.id), publication=publication, boundary=boundary, after=after, marker=str(marker))
            process = worker(options)
            try:
                process.stdin.write(json.dumps(options, default=str)); process.stdin.close()
                deadline = time.monotonic() + 30
                while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
                    await asyncio.sleep(.025)
                assert marker.exists(), process.stderr.read() if process.poll() is not None else 'Worker startup deadline exceeded'
                process.kill()
                await asyncio.to_thread(process.wait, 10)
                assert process.returncode != 0
            finally:
                if process.poll() is None:
                    process.kill(); process.wait(timeout=10)
            fresh = await repo.get(Job, job.id)
            assert fresh.workflow_token, 'Hard exit must retain writer guard'
            with pytest.raises(WorkflowError):
                async with job_guard(repo, job.id):
                    pytest.fail('Unclean writer must not be silently taken over')
            selected = old if boundary == 'pointer' and not after else target
            assert (await repo.active_scoring(job.id)).id == selected.id
            restart = dict(options, action='recover', target=str(selected.id), token=fresh.workflow_token)
            recovered = subprocess.run([sys.executable, '-B', '-m', 'scripts.activation_fault_probe_worker'],
                input=json.dumps(restart, default=str), text=True, capture_output=True, timeout=30)
            assert recovered.returncode == 0, recovered.stderr
            final = await repo.get(Job, job.id)
            assert final.workflow_token is None and final.ranking_ready is False
            assert (await repo.active_scoring(job.id)).id == selected.id
            flags = await repo.find(ScoringConfig, {'job_id': job.id, 'is_active': True})
            assert [row.id for row in flags] == [selected.id]
            assert str(final.pending_publication_id) == str(publication if selected.id == target.id else None)
    asyncio.run(run())


def test_real_rematch_reextracts_historical_cv_without_relabel(mongo_uri, tmp_path):
    import httpx
    from bson import ObjectId
    from app.api.application import create_http_app
    from app.models.matching_result import MatchingResult
    from app.services.cv_extractor.extractor import EXTRACTOR_VERSION as CV_EXTRACTOR_VERSION
    from tests.integration.test_workflow_e2e_mongo_http import seed_runtime, login, publish, apply, ranking

    async def run():
        async with isolated_db(mongo_uri) as db:
            container = await seed_runtime(db, tmp_path, mongo_uri)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_http_app(container)), base_url='http://test') as client:
                headers = await login(client)
                job = await publish(client, headers, 'Synthetic Historical Extraction')
                await apply(client, job, 'Historical')
                view = await ranking(client, headers, job, 1, 1)
                sub_id = ObjectId(view['ranked'][0]['current_submission_id'])
                sub = await ApplicationSubmission.get(sub_id)
                result = await MatchingResult.find_one({'submission_id':sub.id, 'is_active':True})
                await db.cv_extractions.update_one({'_id':sub.cv_extraction_id}, {'$set':{'extractor_version':'historical-cv-fixture'}})
                await db.matching_results.update_one({'_id':result.id}, {'$set':{'cv_extractor_version':'historical-cv-fixture'}})
                old_source = deepcopy(await db.cv_extractions.find_one({'_id':sub.cv_extraction_id}))
                old_result = deepcopy(await db.matching_results.find_one({'_id':result.id}))
                await ranking(client, headers, job, 1, 0)
                persisted_job = await Job.get(ObjectId(job['id']))
                await container.processor.rematch_job(persisted_job.id, persisted_job.active_version_id)
                await ranking(client, headers, job, 1, 1)
                refreshed = await ApplicationSubmission.get(sub.id)
                assert refreshed.cv_extraction_id != sub.cv_extraction_id
                assert (await CVExtraction.get(refreshed.cv_extraction_id)).extractor_version == CV_EXTRACTOR_VERSION
                assert await db.cv_extractions.find_one({'_id':sub.cv_extraction_id}) == old_source
                historical = await db.matching_results.find_one({'_id':result.id})
                assert historical['is_active'] is False
                for key in ('cv_extractor_version', 'scoring_snapshot', 'matching_snapshot', 'requirement_matches'):
                    assert historical.get(key) == old_result.get(key)
    asyncio.run(run())


def test_mongo_more_than_100_application_and_submission_pages(mongo_uri):
    async def run():
        async with isolated_db(mongo_uri):
            repo = WorkflowRepository()
            owner = PydanticObjectId()
            job = await Job(company_id=owner, created_by=owner, title='Synthetic pages', public_slug='pages').insert()
            profile = dict(full_name='Synthetic', email='synthetic@example.test', phone='0', address='Fixture')
            apps = [Application(job_id=job.id, candidate_id=PydanticObjectId()) for _ in range(205)]
            for app in apps:
                await app.insert()
                await ApplicationSubmission(application_id=app.id, version_number=1, job_version_id=PydanticObjectId(),
                    cv_document_id=PydanticObjectId(), submitted_profile=profile, processing_status='NEEDS_RESUBMISSION').insert()
            # Extra revisions force a second independent pagination dimension.
            for number in range(2, 106):
                await ApplicationSubmission(application_id=apps[0].id, version_number=number, job_version_id=PydanticObjectId(),
                    cv_document_id=PydanticObjectId(), submitted_profile=profile, processing_status='NEEDS_RESUBMISSION').insert()
            foreign = await Application(job_id=PydanticObjectId(), candidate_id=PydanticObjectId()).insert()
            deleted = await Application(job_id=job.id, candidate_id=PydanticObjectId()).insert()
            from app.models.base import utc_now
            await repo.transition(deleted, {'deleted_at': None}, {'deleted_at': utc_now()})
            actual = await all_rows(repo, Application, {'job_id': job.id, 'deleted_at': None})
            assert len(actual) == 205 and len({row.id for row in actual}) == 205
            assert foreign.id not in {row.id for row in actual}
            entries, records, unranked, issues, counts = await project_pool(repo, None, job, None)
            assert counts == dict(total=205, ranked=0, unranked=205, ranked_with_latest_issue=0, by_state={'NEEDS_RESUBMISSION':205})
            assert not entries and not records and not issues
            row = next(row for row in unranked if row['application_id'] == str(apps[0].id))
            assert row['latest_version'] == 105 and all('final_score' not in value for value in unranked)
    asyncio.run(run())


@pytest.mark.parametrize('change', ['removed', 'type_changed', 'reviewed_alias'])
def test_actual_mongo_multirelease_snapshots_preserve_historical_extraction(mongo_uri, change):
    async def run():
        async with isolated_db(mongo_uri) as db:
            first = TaxonomyService(Repository([concept('Communication', identifier='communication')]))
            next_rows = ([] if change == 'removed' else
                [concept('Communication', identifier='communication', kind='TECHNICAL_SKILL')] if change == 'type_changed' else
                [concept('Communication', identifier='communication', aliases=['trao doi ro rang'])])
            second = TaxonomyService(Repository(next_rows))
            await first.refresh('test-published')
            await second.refresh('synthetic-next-release')
            source = await CVExtraction(candidate_id=PydanticObjectId(), document_id=PydanticObjectId(),
                taxonomy_version=first.version, extractor_version='historical-cv-fixture',
                mentions=[mention(CandidateMention)]).insert()
            original = deepcopy(await db.cv_extractions.find_one({'_id':source.id}))
            historical = dict(kind='CV', source_id=str(source.id), taxonomy_version=first.version,
                normalizer_version='historical-normalizer', extractor_version=source.extractor_version,
                mentions=[mention(CandidateMention).model_dump(mode='json')])
            await db.normalization_snapshots.insert_one(historical)
            historical_before = deepcopy(await db.normalization_snapshots.find_one({'_id':historical['_id']}))
            async def taxonomy(version):
                return {first.version:first, second.version:second}[version]
            snapshots = NormalizationSnapshots(db, SimpleNamespace(taxonomy=taxonomy))
            same, same_id = await snapshots.get('CV', source, first.version)
            changed, changed_id = await snapshots.get('CV', source, second.version)
            warm, warm_id = await snapshots.get('CV', source, second.version)
            assert same.mentions[0].concept_id == 'communication'
            assert changed.mentions[0].concept_id == ('communication' if change == 'reviewed_alias' else None)
            assert changed.mentions[0].normalization_method == ('ALIAS' if change == 'reviewed_alias' else 'UNRESOLVED')
            assert 'SEMANTIC_MAPPING_REVALIDATION_REQUIRED' in changed.mentions[0].detection_reasons
            assert changed_id == warm_id != same_id and warm.mentions == changed.mentions
            assert await db.normalization_snapshots.count_documents({}) == 3
            assert await db.cv_extractions.find_one({'_id':source.id}) == original
            assert await db.normalization_snapshots.find_one({'_id':historical['_id']}) == historical_before
            assert {row['normalizer_version'] async for row in db.normalization_snapshots.find({'_id':{'$ne':historical['_id']}})} == {NORMALIZATION_VERSION}
    asyncio.run(run())

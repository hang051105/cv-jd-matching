"""Recovery inspection on UUID-isolated Mongo only."""
import asyncio

import pytest
from bson import ObjectId
from pymongo import MongoClient

from scripts.thesis_recovery import inspect_job, inventory, delete_orphan_file, delete_orphan_document, rollback_provisioning
from tests.integration.test_persistence import isolated_db, seed_fixture
from app.core.exceptions import WorkflowError
from app.models.job import Job, JobVersion
from app.repositories.workflow_repository import WorkflowRepository
from app.services.workflow.coordination import job_guard

pytestmark = pytest.mark.integration


def test_inspection_inventory_preserves_history_and_private_content(mongo_uri, tmp_path):
    async def run():
        async with isolated_db(mongo_uri) as db:
            f = await seed_fixture()
            orphan = ObjectId()
            held = tmp_path / 'held.pdf'
            held.write_bytes(b'synthetic')
            loose = tmp_path / 'loose.pdf'
            loose.write_bytes(b'synthetic')
            await db.documents.update_one({'_id': f['document'].id}, {'$set': {'storage_path': str(held)}})
            await db.documents.insert_one({'_id': orphan, 'raw_text': 'PRIVATE_CV', 'storage_path': str(tmp_path / 'missing.pdf')})
            await db.jobs.update_one({'_id': f['job'].id}, {'$set': {'workflow_token': 'stopped-writer'}})
            before = await db.jobs.find_one({'_id': f['job'].id})
            def inspect():
                with MongoClient(mongo_uri, tz_aware=True) as client:
                    selected = client[db.name]
                    return inspect_job(selected, str(f['job'].id)), inventory(selected, tmp_path)
            state, files = await asyncio.to_thread(inspect)
            assert state['job']['workflow_token'] == 'stopped-writer'
            assert state['submissions'][0]['_id'] == f['submission'].id
            assert str(orphan) in files['orphan_document_ids']
            assert str(f['document'].id) not in files['orphan_document_ids']
            assert files['orphan_files'] == [str(loose.resolve())]
            assert str(orphan) in files['missing_file_document_ids']
            assert 'PRIVATE_CV' not in str((state, files))
            assert 'submitted_profile' not in str(state)
            assert await db.jobs.find_one({'_id': f['job'].id}) == before
            assert held.exists() and loose.exists()
    asyncio.run(run())


@pytest.mark.parametrize('failure_step', ['activate_version', 'point_job'])
def test_publication_interruption_is_inspectable_without_selecting_latest(mongo_uri, monkeypatch, failure_step):
    async def run():
        async with isolated_db(mongo_uri) as db:
            f = await seed_fixture()
            repo = WorkflowRepository()
            target = await repo.insert(JobVersion.model_validate(f['version'].model_dump() | {
                'id': None, 'version_number': 2, 'status': 'CONFIRMED'}))
            original = repo.transition
            async def fail(document, expected, values):
                if (failure_step == 'activate_version' and isinstance(document, JobVersion)
                        and document.id == target.id and values.get('status') == 'PUBLISHED'):
                    raise RuntimeError('injected activation interruption')
                if (failure_step == 'point_job' and isinstance(document, Job)
                        and values.get('active_version_id') == target.id):
                    raise RuntimeError('injected pointer interruption')
                return await original(document, expected, values)
            monkeypatch.setattr(repo, 'transition', fail)
            with pytest.raises(WorkflowError) as error:
                async with job_guard(repo, f['job'].id) as locked:
                    await repo.publish(locked, target)
            assert error.value.code == 'PUBLICATION_INCOMPLETE'
            job = await repo.get(Job, f['job'].id)
            assert job.active_version_id == f['version'].id
            assert job.workflow_token is None and not job.ranking_ready
            assert job.workflow_error['code'] == 'PUBLICATION_INCOMPLETE'
            assert (await repo.get(JobVersion, f['version'].id)).status == 'SUPERSEDED'
            assert (await repo.get(JobVersion, target.id)).status == (
                'CONFIRMED' if failure_step == 'activate_version' else 'PUBLISHED')
            assert await db.job_versions.count_documents({'job_id': job.id}) == 2
    asyncio.run(run())


def test_persisted_lock_is_not_taken_over_after_restart(mongo_uri):
    async def run():
        async with isolated_db(mongo_uri) as db:
            f = await seed_fixture()
            await db.jobs.update_one({'_id': f['job'].id}, {'$set': {'workflow_token': 'old-process-token'}})
            with pytest.raises(WorkflowError) as error:
                async with job_guard(WorkflowRepository(), f['job'].id):
                    pytest.fail('A persisted writer lock was stolen')
            assert error.value.code == 'STATE_CONFLICT'
            assert (await db.jobs.find_one({'_id': f['job'].id}))['workflow_token'] == 'old-process-token'
    asyncio.run(run())


def test_gc_rechecks_historical_references_paths_hash_and_separates_document_from_file(mongo_uri, tmp_path):
    async def run():
        async with isolated_db(mongo_uri) as db:
            f = await seed_fixture()
            held = tmp_path/'held.pdf'; held.write_bytes(b'held')
            loose = tmp_path/'loose.pdf'; loose.write_bytes(b'loose')
            orphan = ObjectId()
            await db.documents.update_one({'_id':f['document'].id},{'$set':{'storage_path':str(held)}})
            await db.documents.insert_one({'_id':orphan,'storage_path':str(loose)})
            # Soft deletion is not permission to remove source history.
            await db.applications.update_one({'_id':f['application'].id},{'$set':{'deleted_at':f['application'].created_at}})
            def clean():
                import hashlib
                with MongoClient(mongo_uri) as client:
                    selected = client[db.name]
                    with pytest.raises(ValueError): delete_orphan_document(selected,tmp_path,str(f['document'].id),str(held))
                    with pytest.raises(ValueError): delete_orphan_file(selected,tmp_path,str(loose),hashlib.sha256(b'loose').hexdigest())
                    with pytest.raises(ValueError): delete_orphan_document(selected,tmp_path,str(orphan),'different')
                    delete_orphan_document(selected,tmp_path,str(orphan),str(loose))
                    assert loose.exists() and held.exists()
                    with pytest.raises(ValueError): delete_orphan_file(selected,tmp_path,str(loose),'0'*64)
                    delete_orphan_file(selected,tmp_path,str(loose),hashlib.sha256(b'loose').hexdigest())
                    with pytest.raises(ValueError): delete_orphan_file(selected,tmp_path.parent,str(held),hashlib.sha256(b'held').hexdigest())
                    assert held.exists() and not loose.exists()
            await asyncio.to_thread(clean)
    asyncio.run(run())


def test_pending_account_provisioning_can_compensate_but_approved_account_cannot(mongo_uri, tmp_path):
    async def run():
        async with isolated_db(mongo_uri) as db:
            f = await seed_fixture(); reserved = ObjectId(); co = ObjectId()
            await db.companies.insert_one({'_id':co,'name':'Pending','registration_status':'PENDING',
                'company_code':None,'primary_recruiter_id':reserved,'provisioning_token':'stopped'})
            await db.users.insert_one({'_id':reserved,'name':'Temporary','email':'temp@example.test',
                'company_id':co,'role':'RECRUITER','account_status':'APPROVED','must_change_password':True,'token_version':0,'password_hash':'hash'})
            def clean():
                with MongoClient(mongo_uri) as client:
                    selected = client[db.name]
                    with pytest.raises(ValueError): rollback_provisioning(selected,str(co),'wrong')
                    rollback_provisioning(selected,str(co),'stopped')
                    assert selected.users.find_one({'_id':reserved}) is None
                    assert selected.companies.find_one({'_id':co})['primary_recruiter_id'] is None
                    with pytest.raises(ValueError): rollback_provisioning(selected,str(f['company'].id),'stopped')
            await asyncio.to_thread(clean)
    asyncio.run(run())


def test_incomplete_initial_application_does_not_hide_next_complete_page(mongo_uri, tmp_path):
    from app.models.application import Application
    from app.models.candidate import Candidate
    from app.services.applications.queries import ApplicationQueries
    from app.services.workflow.access import Actor
    async def run():
        async with isolated_db(mongo_uri) as db:
            f = await seed_fixture()
            repo = WorkflowRepository()
            candidate = await repo.insert(Candidate(full_name='Incomplete', email='incomplete@example.test', phone='1', address='HN'))
            incomplete = await repo.insert(Application(job_id=f['job'].id, candidate_id=candidate.id))
            queries = ApplicationQueries(repo, None, None)
            actor = Actor(str(f['user'].id), 'RECRUITER', str(f['company'].id))
            rows = await queries.listing(actor, limit=1)
            assert len(rows) == 1 and rows[0]['application_id'] == str(f['application'].id)
            with pytest.raises(WorkflowError) as error:
                await queries.detail(actor, f['job'].id, incomplete.id)
            assert error.value.code == 'APPLICATION_INCOMPLETE'
            assert await db.applications.count_documents({}) == 2
    asyncio.run(run())

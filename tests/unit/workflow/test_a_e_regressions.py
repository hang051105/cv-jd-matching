import asyncio
from types import SimpleNamespace
from hashlib import sha256

import pytest
from app.core.exceptions import WorkflowError
from app.models.application import Application, ApplicationSubmission
from app.models.job import Job
from app.schemas.workflow import ApplyProfile
from app.services.processing.offline_recovery import OfflineRecovery
from app.services.workflow.coordination import job_guard
from scripts.thesis_recovery import inventory, delete_orphan_file
from .test_application_processing import setup, submit, PDF

pytestmark = pytest.mark.usefixtures('offline_documents')

class Crash(BaseException):
    pass

@pytest.mark.parametrize('boundary', ['ranking_block', 'pointer', 'ack'])
def test_promotion_crash_recovers_exact_artifacts_without_reextracting(tmp_path, boundary):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        original = e.repo.transition
        async def crash(document, expected, values):
            hit = ((boundary == 'ranking_block' and isinstance(document, Job) and values == {'ranking_ready': False})
                or (boundary == 'pointer' and isinstance(document, Application) and values.get('current_submission_id') == sub.id)
                or (boundary == 'ack' and isinstance(document, ApplicationSubmission) and values == {'finalization_pending': False}))
            if hit:
                raise Crash()
            return await original(document, expected, values)
        e.repo.transition = crash
        with pytest.raises(Crash):
            await e.processor.process(sub.id)
        e.repo.transition = original
        saved = await e.repo.get(ApplicationSubmission, sub.id)
        assert saved.processing_status == 'PROCESSED' and saved.finalization_pending
        result = await e.matching.get_active_matching_result(sub.id, e.version.id)
        recovered = await OfflineRecovery(SimpleNamespace(processor=e.processor)).submission(
            sub.id, saved.cv_extraction_id, result.id, str(result.id), 'PROCESSED')
        assert not recovered.finalization_pending
        assert (await e.repo.get(Application, sub.application_id)).current_submission_id == sub.id
        assert (await e.repo.get(Job, e.job.id)).ranking_ready
        assert len(e.extraction_calls) == 1
        assert len(await e.repo.find(type(result), {'submission_id': sub.id})) == 1
    asyncio.run(run())

def test_initial_submission_write_failure_can_be_resubmitted_but_history_stays_protected(tmp_path):
    async def run():
        e = await setup(tmp_path)
        original = e.repo.insert
        async def fail(document):
            if isinstance(document, ApplicationSubmission):
                raise RuntimeError('injected initial insert failure')
            return await original(document)
        e.repo.insert = fail
        with pytest.raises(RuntimeError):
            await submit(e)
        e.repo.insert = original
        profile = ApplyProfile(full_name='Person', email='person@example.com', phone='123', address='Address')
        credentials = {}
        sub = await e.apply.submit('job', profile, PDF, 'cv.pdf', credentials=credentials)
        assert sub.version_number == 1 and credentials['update_token']
        with pytest.raises(WorkflowError) as error:
            await e.apply.submit('job', profile, PDF, 'cv.pdf')
        assert error.value.code == 'UPDATE_TOKEN_REQUIRED'
        assert len(await e.repo.find(ApplicationSubmission, {'application_id': sub.application_id})) == 1
    asyncio.run(run())

def test_runtime_marker_is_not_an_orphan_or_deletable(tmp_path):
    class Collection:
        def find(self, *args): return []
        def find_one(self, *args): return None
    class Database:
        def __getattr__(self, name): return Collection()
        def __getitem__(self, name): return Collection()
    db = Database()
    marker = tmp_path / '.writer-example'
    marker.write_bytes(b'identity')
    loose = tmp_path / 'loose.pdf'
    loose.write_bytes(b'pdf')
    assert inventory(db, tmp_path)['orphan_files'] == [str(loose.resolve())]
    with pytest.raises(ValueError, match='ownership markers'):
        delete_orphan_file(db, tmp_path, marker, sha256(b'identity').hexdigest())
    assert marker.read_bytes() == b'identity'
    delete_orphan_file(db, tmp_path, loose, sha256(b'pdf').hexdigest())
    assert not loose.exists()


def test_queue_restart_recovers_processed_gap_and_does_not_report_done_early(tmp_path):
    from app.services.processing.queue import ProcessingQueue
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        await e.processor.process(sub.id)
        saved = await e.repo.get(ApplicationSubmission, sub.id)
        app = await e.repo.get(Application, sub.application_id)
        await e.repo.transition(app, {}, {'current_submission_id': None})
        await e.repo.transition(saved, {}, {'finalization_pending': True})
        task = {'_id': f'CV:{sub.id}', 'kind': 'CV', 'entity_id': sub.id, 'state': 'RUNNING', 'storage_id': 'owned'}
        class Cursor:
            def __init__(self, rows): self.rows = rows
            def __aiter__(self):
                async def items():
                    for row in self.rows: yield row.copy()
                return items()
        class Tasks:
            def find(self, query): return Cursor([task])
            async def update_one(self, query, update): task.update(update['$set'])
        class Empty:
            def find(self, query): return Cursor([])
        db = SimpleNamespace(processing_tasks=Tasks(), jobs=Empty(), companies=Empty())
        owner = SimpleNamespace(storage_id='owned', prefix='owned:', token_prefix='owned:')
        queue = ProcessingQueue(db, SimpleNamespace(), owner)
        services = SimpleNamespace(processor=e.processor)
        queue.services = services
        assert await queue.execute(task) == ('RECOVERY_REQUIRED', 'FINALIZATION_INCOMPLETE')
        await queue.recover(services)
        assert task['state'] == 'PENDING'
        assert await queue.execute(task) == ('DONE', None)
        assert not (await e.repo.get(ApplicationSubmission, sub.id)).finalization_pending
        assert (await e.repo.get(Application, app.id)).current_submission_id == sub.id
        assert len(e.extraction_calls) == 1
    asyncio.run(run())


def test_job_write_exception_after_processed_transition_rolls_back_to_failed(tmp_path):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        original = e.repo.transition
        fired = False
        async def fail(document, expected, values):
            nonlocal fired
            if not fired and isinstance(document, Job) and values == {'ranking_ready': False}:
                fired = True
                raise RuntimeError('injected job write failure')
            return await original(document, expected, values)
        e.repo.transition = fail
        await e.processor.process(sub.id)
        saved = await e.repo.get(ApplicationSubmission, sub.id)
        assert saved.processing_status == 'FAILED' and not saved.finalization_pending
        assert saved.processing_error.code == 'FINALIZATION_FAILED'
        assert (await e.repo.get(Application, sub.application_id)).current_submission_id is None
    asyncio.run(run())

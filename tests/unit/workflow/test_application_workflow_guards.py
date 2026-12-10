import asyncio
from unittest.mock import AsyncMock
from types import SimpleNamespace

import pytest

from app.core.exceptions import WorkflowError
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import Candidate
from app.models.document import StoredDocument
from app.schemas.workflow import ApplyProfile
from app.services.applications.queries import ApplicationQueries
from .test_application_processing import setup, PDF

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_email_alone_cannot_replace_a_cv_and_capability_cannot_cross_applications(tmp_path):
    async def run():
        e = await setup(tmp_path)
        profile = ApplyProfile(full_name='Original', email='person@example.test', phone='123', address='Address')
        credentials = {}
        first = await e.apply.submit('job', profile, PDF, 'first.pdf', credentials=credentials)
        other = {}
        await e.apply.submit('job', profile.model_copy(update={'email': 'other@example.test'}), PDF, 'other.pdf', credentials=other)
        documents = len(await e.repo.find(StoredDocument, {}))
        for token in (None, other['update_token'], 'wrong' * 10):
            with pytest.raises(WorkflowError) as error:
                await e.apply.submit('job', profile.model_copy(update={'full_name': 'Attacker'}), PDF, 'replacement.pdf', update_token=token)
            assert error.value.code == 'UPDATE_TOKEN_REQUIRED'
        assert len(await e.repo.find(StoredDocument, {})) == documents
        assert len(await e.repo.find(ApplicationSubmission, {'application_id': first.application_id})) == 1
        app = await e.repo.get(Application, first.application_id)
        assert credentials['update_token'] != app.update_token_hash
        second_credentials = {}
        second = await e.apply.submit('job', profile.model_copy(update={'full_name': 'Authorized'}), PDF, 'second.pdf',
            update_token=credentials['update_token'], credentials=second_credentials)
        assert second.application_id == first.application_id and second.version_number == 2
        assert second.submitted_profile.full_name == 'Authorized'
        assert (await e.repo.get(Candidate, app.candidate_id)).full_name == 'Original'
        assert second_credentials['tracking_token'] != credentials['tracking_token']
    asyncio.run(run())


def test_manual_viewed_can_reverse_rejected_but_automatic_view_cannot():
    async def run():
        repo = SimpleNamespace(transition=AsyncMock(return_value=SimpleNamespace(recruitment_status='VIEWED')))
        queries = ApplicationQueries(repo, None, None)
        queries.application = AsyncMock(return_value=(SimpleNamespace(recruitment_status='REJECTED'), None))
        assert await queries.set_recruitment_status(None, 'a', 'VIEWED', automatic=True) == {'recruitment_status': 'REJECTED'}
        repo.transition.assert_not_awaited()
        assert await queries.set_recruitment_status(None, 'a', 'VIEWED') == {'recruitment_status': 'VIEWED'}
        assert repo.transition.call_args.args[1]['recruitment_status'] == 'REJECTED'
    asyncio.run(run())


def test_invalid_first_upload_does_not_leave_an_application_with_a_lost_code(tmp_path):
    async def run():
        e = await setup(tmp_path)
        with pytest.raises(WorkflowError) as error:
            await e.apply.submit('job', ApplyProfile(full_name='Invalid', email='invalid@example.test',
                phone='123', address='Address'), b'not PDF', 'bad.pdf')
        assert error.value.code == 'INVALID_FILE_TYPE'
        assert not await e.repo.find(Application, {})
        assert not await e.repo.find(Candidate, {})
        assert not await e.repo.find(ApplicationSubmission, {})
    asyncio.run(run())


def test_legacy_writer_guard_cannot_occupy_a_queue_worker_forever(tmp_path):
    from app.services.processing.queue import ProcessingQueue
    from .test_application_processing import submit
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        await e.repo.transition(e.job, {}, {'workflow_token': 'legacy-unowned-token'})
        queue = ProcessingQueue(SimpleNamespace(processing_tasks=None), None,
            SimpleNamespace(token_prefix='runtime:owned:boot:'))
        queue.services = SimpleNamespace(processor=e.processor)
        operation = e.processor.process = AsyncMock()
        assert await queue.execute({'kind': 'CV', 'entity_id': sub.id}) == ('RECOVERY_REQUIRED', 'UNOWNED_WRITER_GUARD')
        operation.assert_not_awaited()
    asyncio.run(run())


def test_new_jd_drops_stale_importance_and_retains_old_config(tmp_path):
    from .test_job_lifecycle import setup as job_setup, reviewed
    from app.models.scoring_config import ScoringConfig
    from app.models.job import JobVersion
    async def run():
        service, repo, actor, job, first = await job_setup(tmp_path)
        await reviewed(service, actor, job, first)
        await service.publish(actor, job.id, 1)
        old = await repo.active_scoring(job.id)
        await repo.transition(old, {}, {'importance_overrides': {'fixture': 'HIGH'}})
        second = await service.create_version(actor, job.id, 't1', raw_text='Python')
        await service.extract(second.id)
        second = await repo.get(JobVersion, second.id)
        atoms = [atom.model_copy(update={'id': 'new-atom'}) for atom in second.requirement_atoms]
        clauses = [clause.model_copy(update={'id': 'new-clause',
            'expression': clause.expression.model_copy(update={'atom_id': 'new-atom'})}) for clause in second.requirement_clauses]
        await repo.transition(second, {}, {'requirement_atoms': atoms, 'requirement_clauses': clauses,
            'review_items': [item.model_copy(update={'resolved': True}) for item in second.review_items]})
        await service.confirm(actor, job.id, 2, expected_revision=0)
        await service.publish(actor, job.id, 2)
        assert (await repo.active_scoring(job.id)).importance_overrides == {}
        historical = await repo.get(ScoringConfig, old.id)
        assert historical.importance_overrides == {'fixture': 'HIGH'} and not historical.is_active
    asyncio.run(run())

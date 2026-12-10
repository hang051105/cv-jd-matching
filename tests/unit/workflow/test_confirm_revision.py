import asyncio

import pytest

from app.core.exceptions import WorkflowError
from app.models.job import JobVersion
from app.schemas.workflow import InterpretationPatch
from .test_job_lifecycle import setup

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_confirm_rejects_content_changed_during_validation(tmp_path):
    async def run():
        service, repo, actor, job, version = await setup(tmp_path)
        await service.extract(version.id)
        current = await repo.get(JobVersion, version.id)
        patch = InterpretationPatch(**current.model_dump(include=set(InterpretationPatch.model_fields)))
        patch.review_items = [r.model_copy(update={'resolved': True}) for r in patch.review_items]
        # Characterize the actual race: content changes after confirm read/validation.
        patched = await service.patch(actor, job.id, 1, patch, expected_revision=current.content_revision)
        original = repo.active_scoring
        async def concurrent_patch(job_id):
            row = await repo.get(JobVersion, version.id)
            await repo.transition(row, {'status': 'NEEDS_REVIEW'}, {'requirement_clauses': [],
                **({'content_revision': row.content_revision + 1} if hasattr(row, 'content_revision') else {})})
            return await original(job_id)
        repo.active_scoring = concurrent_patch
        with pytest.raises(WorkflowError) as error:
            await service.confirm(actor, job.id, 1, expected_revision=patched.content_revision)
        assert error.value.status_code == 409
        assert (await repo.get(JobVersion, version.id)).status == 'NEEDS_REVIEW'
    asyncio.run(run())


def test_revision_patch_and_confirm_contract(tmp_path):
    async def run():
        service, repo, actor, job, version = await setup(tmp_path)
        await service.extract(version.id)
        current = await repo.get(JobVersion, version.id)
        patch = InterpretationPatch(**current.model_dump(include=set(InterpretationPatch.model_fields)))
        patch.review_items = [r.model_copy(update={'resolved': True}) for r in patch.review_items]
        saved = await service.patch(actor, job.id, 1, patch, expected_revision=0)
        assert saved.content_revision == 1
        for action in ('patch', 'confirm'):
            with pytest.raises(WorkflowError) as rejected:
                if action == 'patch':
                    await service.patch(actor, job.id, 1, patch, expected_revision=0)
                else:
                    await service.confirm(actor, job.id, 1, expected_revision=0)
            assert rejected.value.status_code == 409
            assert (await repo.get(JobVersion, version.id)).model_dump() == saved.model_dump()
        confirmed = await service.confirm(actor, job.id, 1, expected_revision=1)
        assert confirmed.content_revision == 1 and confirmed.status == 'CONFIRMED'
        assert (await service.publish(actor, job.id, 1)).status == 'PUBLISHED'
    asyncio.run(run())


@pytest.mark.parametrize('body', [None, {}, {'expected_revision': -1}, {'expected_revision': True}])
def test_confirm_api_requires_valid_revision(tmp_path, body):
    from .test_api_workflows import fixture
    e, client = fixture(tmp_path)
    with client:
        response = client.post(f'/jobs/{e.job.id}/versions/1/confirm',
            headers={'Authorization': 'Bearer recruiter'}, json=body)
    assert response.status_code == 422

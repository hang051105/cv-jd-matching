import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.core.exceptions import WorkflowError
from app.models.application import Application
from app.services.applications.queries import ApplicationQueries
from app.services.jobs.job_version_service import JobWorkflowService
from app.services.workflow.access import Actor
from app.services.workflow.admin import AdminService

RECRUITER = Actor('recruiter', 'RECRUITER', 'company')
ADMIN = Actor('admin', 'ADMIN', None)


def test_preview_extracts_without_saving_anything():
    async def run():
        repo = SimpleNamespace(insert=AsyncMock(), transition=AsyncMock())
        storage = SimpleNamespace(save=Mock())
        parsed = SimpleNamespace(document=SimpleNamespace(canonical_text='Python'))
        extracted = SimpleNamespace(model_dump=lambda **kwargs: {'taxonomy_version': '1.0.0'})
        extractor = SimpleNamespace(extract=Mock(return_value=extracted))
        runtime = SimpleNamespace(default_taxonomy_version=AsyncMock(return_value='1.0.0'),
            jd_extractor=AsyncMock(return_value=extractor),
            parser=SimpleNamespace(parse_text=Mock(return_value=parsed)))
        result = await JobWorkflowService(repo, runtime, storage).preview(RECRUITER, raw_text='Python', title=None)
        assert result['taxonomy_version'] == '1.0.0'
        repo.insert.assert_not_awaited()
        repo.transition.assert_not_awaited()
        storage.save.assert_not_called()
        assert len(extractor.extract.call_args.kwargs['document_id']) == 24
        with pytest.raises(WorkflowError):
            await JobWorkflowService(repo, runtime, storage).preview(ADMIN, raw_text='Python', title=None)
    asyncio.run(run())


def test_admin_dashboard_is_read_only_and_requires_admin():
    async def run():
        repo = SimpleNamespace(company_statistics=AsyncMock(return_value=[
            {'company_id':'1', 'jobs':3, 'open_jobs':2, 'recruiters':4, 'pending_recruiters':1},
            {'company_id':'2', 'jobs':0, 'open_jobs':0, 'recruiters':1, 'pending_recruiters':0}]))
        service = AdminService(repo)
        with pytest.raises(WorkflowError):
            await service.dashboard(RECRUITER)
        repo.company_statistics.assert_not_awaited()
        result = await service.dashboard(ADMIN)
        assert result['totals'] == {'companies':2, 'jobs':3, 'open_jobs':2, 'recruiters':5, 'pending_recruiters':1}
    asyncio.run(run())


@pytest.mark.parametrize('current', ['INTERVIEW', 'REJECTED', 'VIEWED'])
def test_opening_profile_never_overwrites_a_recruitment_decision(current):
    async def run():
        repo = SimpleNamespace(transition=AsyncMock())
        service = ApplicationQueries(repo, None, None)
        service.application = AsyncMock(return_value=(SimpleNamespace(recruitment_status=current), None))
        result = await service.set_recruitment_status(RECRUITER, 'application', 'VIEWED', automatic=True)
        assert result['recruitment_status'] == current
        repo.transition.assert_not_awaited()
    asyncio.run(run())


def test_new_profile_marked_viewed_updates_only_recruitment_status():
    async def run():
        repo = SimpleNamespace(transition=AsyncMock(return_value=SimpleNamespace(recruitment_status='VIEWED')))
        service = ApplicationQueries(repo, None, None)
        service.application = AsyncMock(return_value=(SimpleNamespace(recruitment_status='NEW'), None))
        assert await service.set_recruitment_status(RECRUITER, 'a', 'VIEWED') == {'recruitment_status':'VIEWED'}
        args = repo.transition.call_args.args
        assert args[2] == {'recruitment_status':'VIEWED'}
        assert {'recruitment_status': {'$exists':False}} in args[1]['$or']
    asyncio.run(run())


def test_admin_cannot_delete_job():
    async def run():
        repo = SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(deleted_at=None, company_id='company')))
        service = JobWorkflowService(repo, None, None)
        with pytest.raises(WorkflowError) as error:
            await service.delete(ADMIN, 'job')
        assert error.value.code == 'FORBIDDEN'
    asyncio.run(run())


@pytest.mark.usefixtures('offline_documents')
def test_legacy_application_defaults_new_without_altering_current_submission():
    app = Application(job_id='a'*24, candidate_id='b'*24, current_submission_id='c'*24)
    assert app.recruitment_status == 'NEW'
    assert str(app.current_submission_id) == 'c'*24


def test_preview_http_uses_read_only_operation():
    from fastapi.testclient import TestClient
    from app.api.application import create_http_app
    class Auth:
        async def current_user(self, token):
            return RECRUITER
        def actor(self, user):
            return user
    jobs = SimpleNamespace(preview=AsyncMock(return_value={'taxonomy_version':'1.0.0'}),
        create=AsyncMock(), create_version=AsyncMock())
    with TestClient(create_http_app(SimpleNamespace(auth=Auth(), jobs=jobs))) as client:
        assert client.post('/jobs/preview', json={'raw_jd_text':'Python'}).status_code == 401
        response = client.post('/jobs/preview', json={'raw_jd_text':'Python'},
            headers={'Authorization':'Bearer recruiter'})
        assert response.status_code == 200
        jobs.preview.assert_awaited_once_with(RECRUITER, None, raw_text='Python', title=None, input_context='AUTO')
        jobs.create.assert_not_awaited()
        jobs.create_version.assert_not_awaited()


@pytest.mark.usefixtures('offline_documents')
@pytest.mark.parametrize('actor', [ADMIN, Actor('r', 'RECRUITER', 'd'*24)])
def test_recruitment_status_denies_other_company_and_admin(actor):
    from app.models.job import Job
    async def run():
        application = Application(job_id='a'*24, candidate_id='b'*24)
        job = Job(id='a'*24, company_id='c'*24, created_by='e'*24, title='Job', public_slug='job')
        repo = SimpleNamespace(get=AsyncMock(side_effect=[application, job]), transition=AsyncMock())
        service = ApplicationQueries(repo, None, None)
        with pytest.raises(WorkflowError) as error:
            await service.set_recruitment_status(actor, 'a'*24, 'REJECTED')
        assert error.value.code == 'FORBIDDEN'
        repo.transition.assert_not_awaited()
    asyncio.run(run())


def test_unreadable_preview_does_not_persist_and_returns_input_error():
    from app.services.document_parser.exceptions import InvalidPDFError
    async def run():
        repo = SimpleNamespace(insert=AsyncMock())
        storage = SimpleNamespace(save=Mock())
        runtime = SimpleNamespace(jd_extractor=AsyncMock(),
            parser=SimpleNamespace(parse_file=Mock(side_effect=InvalidPDFError('malformed'))))
        with pytest.raises(WorkflowError) as error:
            await JobWorkflowService(repo, runtime, storage).preview(RECRUITER, '1.0.0',
                content=b'%PDF-broken', filename='jd.pdf')
        assert error.value.status_code == 422
        assert error.value.code == 'INVALID_PDF'
        repo.insert.assert_not_awaited()
        storage.save.assert_not_called()
    asyncio.run(run())

"""HTTP contracts using real workflows and memory repositories; no live server."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.application import create_http_app
from app.core.exceptions import WorkflowError
from app.models.application import Application, ApplicationSubmission
from app.models.job import Job
from app.services.applications.public_jobs import PublicJobService
from app.services.applications.queries import ApplicationQueries
from app.services.jobs.job_version_service import JobWorkflowService
from app.services.workflow.access import Actor
from .test_application_processing import setup, PDF

pytestmark = pytest.mark.usefixtures('offline_documents')


def fixture(tmp_path):
    e = asyncio.run(setup(tmp_path))
    class Jobs:
        async def get_by_public_slug(self, slug):
            return await e.repo.get(Job, e.job.id) if slug == 'job' else None
    class Auth:
        async def current_user(self, token):
            if token == 'recruiter':
                return e.actor
            if token == 'other':
                return Actor('c' * 24, 'RECRUITER', 'c' * 24)
            raise WorkflowError('UNAUTHENTICATED', 'Authentication required.', 401)
        def actor(self, user):
            return user
    public = PublicJobService(e.repo, Jobs())
    e.apply.public_jobs = public
    class MemoryQueries(ApplicationQueries):
        async def latest(self, app):
            # The production query uses Mongo sorting. This HTTP fixture uses
            # the same latest-version contract against its in-memory records.
            rows = await e.repo.find(ApplicationSubmission, {'application_id': app.id})
            return max(rows, key=lambda row: row.version_number, default=None)
    services = SimpleNamespace(auth=Auth(), public_jobs=public, apply=e.apply, processor=e.processor,
        jobs=JobWorkflowService(e.repo, None, e.processor.storage), scoring=e.scoring,
        queries=MemoryQueries(e.repo, e.matching, e.processor.storage, runtime=e.pipeline.runtime))
    return e, TestClient(create_http_app(services), raise_server_exceptions=True)


def test_public_multipart_schedules_after_persistence_and_hides_results(tmp_path):
    e, client = fixture(tmp_path)
    with client:
        public = client.get('/public/jobs/job')
        assert public.status_code == 200 and set(public.json()) == {'title', 'slug', 'description', 'company_name', 'sections', 'metadata'}
        response = client.post('/public/jobs/job/apply', data={'full_name': 'Form', 'email': 'mail@example.com',
            'phone': '0123', 'address': 'VN'}, files={'cv': ('original.pdf', PDF, 'application/pdf')})
        assert response.status_code == 202
        assert set(response.json()) == {'receipt', 'status', 'update_token', 'tracking_token'}
        sub = asyncio.run(e.repo.find(ApplicationSubmission, {'receipt_code': response.json()['receipt']}))[0]
        assert sub.processing_status == 'PROCESSED'
        app = asyncio.run(e.repo.get(Application, sub.application_id))
        assert app.current_submission_id == sub.id
        ranking_url = f'/jobs/{e.job.id}/ranking'
        assert client.get(ranking_url).status_code == 401
        assert client.get(ranking_url, headers={'Authorization': 'Bearer other'}).status_code == 403
        ranking = client.get(ranking_url, headers={'Authorization': 'Bearer recruiter'})
        assert ranking.status_code == 200 and ranking.json()['ranked'][0]['rank'] == 1
        cv_url = f'/applications/{app.id}/cv'
        assert client.get(cv_url).status_code == 401
        assert client.get(cv_url, headers={'Authorization': 'Bearer other'}).status_code == 403
        cv = client.get(cv_url, headers={'Authorization': 'Bearer recruiter'})
        assert cv.status_code == 200 and cv.content == PDF
        detail = client.get(f'/jobs/{e.job.id}/applications/{app.id}', headers={'Authorization': 'Bearer recruiter'})
        assert detail.status_code == 200
        assert detail.json()['candidate_profile']['full_name'] == 'Form'
        assert detail.json()['matching']['explanation_snapshot']['diagnostics'] == ['POLICY_UNRESOLVED']


@pytest.mark.parametrize('changes,content', [({'phone': ''}, PDF), ({'role': 'ADMIN'}, PDF), ({}, b'not PDF')])
def test_invalid_public_apply_does_not_schedule_or_create_submission(tmp_path, changes, content):
    e, client = fixture(tmp_path)
    with client:
        response = client.post('/public/jobs/job/apply', data={'full_name': 'Form', 'email': 'mail@example.com',
            'phone': '0123', 'address': 'VN'} | changes, files={'cv': ('cv.pdf', content, 'application/pdf')})
        assert response.status_code == 422
        assert not asyncio.run(e.repo.find(ApplicationSubmission, {}))
        assert not e.extraction_calls and e.pipeline.matches == 0


def test_closed_job_rejects_public_apply(tmp_path):
    e, client = fixture(tmp_path)
    asyncio.run(e.repo.transition(e.job, {}, {'status': 'CLOSED'}))
    with client:
        assert client.get('/public/jobs/job').status_code == 404
        response = client.post('/public/jobs/job/apply', data={'full_name': 'Form', 'email': 'mail@example.com',
            'phone': '0123', 'address': 'VN'}, files={'cv': ('cv.pdf', PDF, 'application/pdf')})
        assert response.status_code == 404
        assert not asyncio.run(e.repo.find(ApplicationSubmission, {}))


def test_scoring_api_company_boundary_and_config_validation(tmp_path):
    e, client = fixture(tmp_path)
    with client:
        url = f'/jobs/{e.job.id}/scoring-config'
        assert client.get(url).status_code == 401
        assert client.get(url, headers={'Authorization': 'Bearer other'}).status_code == 403
        headers = {'Authorization': 'Bearer recruiter'}
        assert client.get(url, headers=headers).json()['version'] == 1
        bad = client.put(url, headers=headers, json={'config': {'category_weights': {'technical': 2}}})
        assert bad.status_code == 422
        good = client.put(url, headers=headers, json={'config': {}})
        assert good.status_code == 200 and good.json()['version'] == 2
        assert e.pipeline.matches == 0


def test_production_app_import_does_not_connect(monkeypatch):
    import importlib
    import app.core.database
    def forbidden(*args, **kwargs):
        pytest.fail('Import must not connect to a database')
    monkeypatch.setattr(app.core.database, 'init_db', forbidden)
    module = importlib.import_module('app.main')
    assert module.app.title == 'CV–JD Matching System'


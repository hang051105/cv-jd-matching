"""Read-only frontend navigation; no database connection or write."""
import asyncio
from types import SimpleNamespace

import pytest
from beanie import PydanticObjectId
from fastapi.testclient import TestClient
from app.api.application import create_http_app
from app.core.exceptions import WorkflowError
from app.models.job import Job, JobVersion
from app.services.jobs.job_version_service import JobWorkflowService
from app.services.workflow.access import Actor

pytestmark = pytest.mark.usefixtures('offline_documents')


def fixture():
    job = Job(id=PydanticObjectId('a' * 24), company_id='b' * 24,
              title='Backend', public_slug='backend', created_by='c' * 24)
    version = JobVersion(id=PydanticObjectId('d' * 24), job_id=job.id,
        version_number=3, source_type='TEXT', raw_jd_text='private JD',
        taxonomy_version='1.0.0', extractor_version='2')
    class Repo:
        queries = []
        async def get(self, model, identifier):
            return job if str(identifier) == str(job.id) else None
        async def find(self, model, query, **page):
            self.queries.append((model, query, page))
            return [version]
    repo = Repo()
    return job, repo, JobWorkflowService(repo, None, None)


def test_navigation_summary_and_pagination():
    job, repo, service = fixture()
    rows = asyncio.run(service.versions(Actor('c'*24, 'RECRUITER', 'b'*24), str(job.id), offset=50, limit=50))
    assert rows[0]['version_number'] == 3
    assert set(rows[0]) == {'id', 'version_number', 'status', 'taxonomy_version', 'created_at'}
    assert repo.queries == [(JobVersion, {'job_id': job.id, 'deleted_at': None}, {'offset': 50, 'limit': 50})]


def test_company_denied_before_listing():
    job, repo, service = fixture()
    with pytest.raises(WorkflowError):
        asyncio.run(service.versions(Actor('c'*24, 'RECRUITER', 'e'*24), str(job.id)))
    assert repo.queries == []


def test_http_navigation_authentication_and_validation():
    job, repo, service = fixture()
    class Auth:
        async def current_user(self, token):
            return Actor('c'*24, 'RECRUITER', 'b'*24)
        def actor(self, user):
            return user
    with TestClient(create_http_app(SimpleNamespace(auth=Auth(), jobs=service))) as client:
        url = f'/jobs/{job.id}/versions'
        assert client.get(url).status_code == 401
        headers = {'Authorization': 'Bearer test'}
        assert client.get(url, headers=headers).json()[0]['version_number'] == 3
        assert client.get(url+'?offset=-1', headers=headers).status_code == 422



def test_http_delete_version_requires_auth_and_hides_deleted_version(tmp_path):
    from tests.unit.workflow.test_job_lifecycle import setup
    service,repo,who,job,version = asyncio.run(setup(tmp_path))
    class Auth:
        async def current_user(self, token): return who
        def actor(self, user): return user
    with TestClient(create_http_app(SimpleNamespace(auth=Auth(),jobs=service))) as client:
        url=f'/jobs/{job.id}/versions/1'
        assert client.delete(url).status_code == 401
        headers={'Authorization':'Bearer test'}
        assert client.delete(url,headers=headers).status_code == 200
        assert client.get(url,headers=headers).status_code == 404
        assert client.get(f'/jobs/{job.id}/versions',headers=headers).json() == []
        assert client.delete(url,headers=headers).status_code == 404

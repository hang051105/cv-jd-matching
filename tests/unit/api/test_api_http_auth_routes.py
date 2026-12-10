"""Requires the declared Phase 11 dev dependencies; no database/network."""
import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip('fastapi', reason='User must install updated requirements-dev.txt for Phase 11 API tests')
pytest.importorskip('httpx', reason='User must install updated requirements-dev.txt for Phase 11 API tests')

from fastapi.testclient import TestClient
from beanie import PydanticObjectId
from app.api.application import create_http_app
from app.core.exceptions import WorkflowError
from app.services.workflow.access import Actor
from app.services.jobs.job_version_service import JobWorkflowService
from app.models.job import Job

pytestmark = pytest.mark.usefixtures('offline_documents')


class Auth:
    async def current_user(self, token):
        if token == 'same-company':
            return Actor('b' * 24, 'RECRUITER', 'a' * 24)
        if token == 'other-company':
            return Actor('c' * 24, 'RECRUITER', 'c' * 24)
        raise WorkflowError('UNAUTHENTICATED', 'Authentication required.', 401)

    def actor(self, user):
        return user


def client():
    job = Job(id=PydanticObjectId('d' * 24), company_id=PydanticObjectId('a' * 24),
        title='Backend', public_slug='backend', created_by=PydanticObjectId('e' * 24))
    class Repo:
        async def get(self, model, identifier):
            return job if str(identifier) == str(job.id) else None
    services = SimpleNamespace(auth=Auth(), jobs=JobWorkflowService(Repo(), None, None))
    return TestClient(create_http_app(services), raise_server_exceptions=False)


def test_authentication_company_scope_and_id_validation():
    with client() as api:
        url = '/jobs/' + 'd' * 24
        assert api.get(url).status_code == 401
        assert api.get(url, headers={'Authorization': 'Bearer same-company'}).status_code == 200
        assert api.get(url, headers={'Authorization': 'Bearer other-company'}).status_code == 403
        assert api.get('/jobs/not-an-id', headers={'Authorization': 'Bearer same-company'}).status_code == 422


def test_invalid_request_does_not_echo_secret():
    with client() as api:
        response = api.post('/auth/register', json={'password': 'PRIVATE_PASSWORD', 'role': 'ADMIN'})
        assert response.status_code == 422
        assert 'PRIVATE_PASSWORD' not in response.text


def test_http_routes_are_wired_without_cv_edit_endpoint():
    with client() as api:
        schema = api.get('/openapi.json').json()
        assert '/jobs/{job_id}/versions/{version}/publish' in schema['paths']
        assert '/applications/{application_id}/cv' in schema['paths']
        assert not any('cv-extraction' in path for path in schema['paths'])

import asyncio
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app.api.application import create_http_app
from app.services.workflow.access import Actor
from app.services.workflow.taxonomy_admin import TaxonomyAdminService
from tests.unit.repositories.test_taxonomy_admin_lifecycle import setup


def test_admin_only_clone_validate_publish_and_published_edit_rejected():
    repo = asyncio.run(setup())
    class Auth:
        async def current_user(self, token):
            return Actor('a'*24, 'ADMIN' if token == 'admin' else 'RECRUITER', None)
        def actor(self, user):
            return user
    container = SimpleNamespace(auth=Auth(), taxonomy_admin=TaxonomyAdminService(repo))
    with TestClient(create_http_app(container)) as client:
        url = '/admin/taxonomy'
        assert client.get(url+'/overview').status_code == 401
        assert client.get(url+'/overview', headers={'Authorization': 'Bearer recruiter'}).status_code == 403
        headers = {'Authorization': 'Bearer admin'}
        state = client.get(url+'/overview', headers=headers).json()
        assert state['default']['version'] == '1.0.0'
        cloned = client.post(url+'/draft', headers=headers, json={
            'version': '1.1.0', 'base_version': '1.0.0', 'change_note': 'Reviewed update'})
        assert cloned.status_code == 201
        concepts = client.get(url+'/1.1.0/concepts', headers=headers).json()
        cid = concepts[0]['concept_id']
        edit = {'entity_type': 'TECHNICAL_SKILL', 'canonical': 'Python language', 'aliases': ['Py'],
            'group': 'Programming', 'review_status': 'ACCEPT', 'same_meaning': True}
        assert client.put(url+f'/1.1.0/concepts/{cid}', headers=headers, json=edit).status_code == 200
        assert client.post(url+'/1.1.0/validate', headers=headers).status_code == 200
        assert client.post(url+'/1.1.0/publish', headers=headers).status_code == 200
        assert client.put(url+f'/1.1.0/concepts/{cid}', headers=headers, json=edit).status_code == 409
        state = client.get(url+'/overview', headers=headers).json()
        assert state['default']['version'] == '1.1.0' and state['draft'] is None


@pytest.mark.parametrize('version,confirmed,status,code', [
    ('1.1.0', True, 200, None),
    ('1.1.0', False, 422, 'NEW_ID_REQUIRED'),
    ('1.0.1', True, 422, 'MINOR_VERSION_REQUIRED'),
])
def test_entity_type_correction_api_forwards_human_confirmation(version, confirmed, status, code):
    repo = asyncio.run(setup())
    class Auth:
        async def current_user(self, token):
            return Actor('a'*24, 'ADMIN', None)
        def actor(self, user):
            return user
    container = SimpleNamespace(auth=Auth(), taxonomy_admin=TaxonomyAdminService(repo))
    with TestClient(create_http_app(container)) as client:
        headers = {'Authorization': 'Bearer admin'}
        root = '/admin/taxonomy'
        assert client.post(root+'/draft', headers=headers, json={
            'version': version, 'base_version': '1.0.0', 'change_note': 'Classification correction'}).status_code == 201
        old = client.get(root+'/1.0.0/concepts', headers=headers).json()[0]
        response = client.put(root+f'/{version}/concepts/{old["concept_id"]}', headers=headers, json={
            'entity_type': 'ROLE', 'canonical': old['canonical'], 'aliases': old['aliases'], 'group': 'BACKEND',
            'review_status': 'ACCEPT', 'same_meaning': confirmed})
        assert response.status_code == status
        if code:
            assert response.json()['error']['code'] == code
        else:
            assert response.json()['concept_id'] == old['concept_id']
            assert response.json()['entity_type'] == 'ROLE'
        assert client.get(root+'/1.0.0/concepts', headers=headers).json()[0] == old

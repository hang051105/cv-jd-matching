import asyncio
from types import SimpleNamespace

import httpx
import pytest

from app.api.application import create_http_app
from app.core.security import hash_password
from app.models.company import Company
from app.models.user import User
from app.repositories.company_repository import CompanyRepository
from app.repositories.user_repository import UserRepository
from app.repositories.workflow_repository import WorkflowRepository
from app.services.auth.service import AuthService
from app.services.workflow.company_registration import CompanyRegistrationService
from app.services.workflow.members import CompanyMembers
from tests.integration.test_persistence import isolated_db
from tests.unit.workflow.test_company_registration_profile import request

pytestmark = pytest.mark.integration


def test_real_http_bootstrap_password_revocation_manager_approval_search_transfer(mongo_uri):
    async def run():
        async with isolated_db(mongo_uri) as db:
            repo = WorkflowRepository()
            admin = await repo.insert(User(name='Admin', email='admin@example.test', role='ADMIN',
                account_status='APPROVED', password_hash=hash_password('admin-password')))
            auth = AuthService(UserRepository(), CompanyRepository(), secret='x'*32)
            app = create_http_app(SimpleNamespace(auth=auth, company_registration=CompanyRegistrationService(repo),
                members=CompanyMembers(repo)))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                async def login(email, password):
                    result = await client.post('/auth/login', json={'email': email, 'password': password})
                    assert result.status_code == 200
                    return {'Authorization': 'Bearer '+result.json()['access_token']}
                admin_headers = await login(admin.email, 'admin-password')
                registered = await client.post('/public/company-registrations', json=request().model_dump())
                assert registered.status_code == 201
                co = await Company.find_one({'registration_status': 'PENDING'})
                approved = await client.post(f'/admin/companies/{co.id}/approve', headers=admin_headers)
                assert approved.status_code == 200
                credentials = approved.json()['initial_credentials']
                code = approved.json()['company_code']; primary = approved.json()['primary_recruiter_id']
                assert len(credentials['temporary_password']) == 16 and len(code) == 8
                again = await client.post(f'/admin/companies/{co.id}/approve', headers=admin_headers)
                assert again.json()['initial_credentials'] is None
                assert await db.users.count_documents({'company_id': co.id}) == 1
                owner_headers = await login(credentials['email'], credentials['temporary_password'])
                assert (await client.get(f'/companies/{co.id}/members', headers=owner_headers)).status_code == 403
                changed = await client.patch('/auth/me', headers=owner_headers, json={'name':'Owner',
                    'email':credentials['email'], 'current_password':credentials['temporary_password'], 'new_password':'owner-password'})
                assert changed.status_code == 200
                assert (await client.get('/auth/me', headers=owner_headers)).status_code == 401
                owner_headers = await login(credentials['email'], 'owner-password')
                assert (await client.get('/auth/me', headers=owner_headers)).json()['is_primary_recruiter']
                member = await client.post('/auth/register', json={'name':'A [special]', 'email':'member@example.test',
                    'password':'member-password', 'company_code':code})
                assert member.status_code == 201 and member.json()['account_status'] == 'PENDING'
                member_id = member.json()['id']
                assert (await client.post('/auth/login', json={'email':'member@example.test','password':'member-password'})).status_code == 403
                url = f'/companies/{co.id}/members/{member_id}/status'
                assert (await client.patch(url, headers=admin_headers, json={'status':'APPROVED'})).status_code == 403
                assert (await client.patch(url, headers=owner_headers, json={'status':'APPROVED'})).status_code == 200
                member_headers = await login('member@example.test', 'member-password')
                rows = await client.get(f'/companies/{co.id}/members', params={'search':'[special]'}, headers=owner_headers)
                assert [r['id'] for r in rows.json()] == [member_id]
                transfer = await client.post(f'/companies/{co.id}/transfer-manager', headers=owner_headers,
                    json={'target_id':member_id,'expected_primary_id':primary})
                assert transfer.status_code == 200
                assert (await client.get(f'/companies/{co.id}/members', headers=owner_headers)).status_code == 403
                assert (await client.get(f'/companies/{co.id}/members', headers=member_headers)).status_code == 200
                assert (await client.post(f'/companies/{co.id}/transfer-manager', headers=admin_headers,
                    json={'target_id':primary,'expected_primary_id':primary})).status_code == 409
                assert credentials['temporary_password'] not in str(await db.companies.find_one({'_id': co.id}))
                # Legacy approved company documents may predate registration_status.
                await db.companies.update_one({'_id':co.id},{'$unset':{'registration_status':''}})
                legacy = await client.post('/auth/register',json={'name':'Legacy member','email':'legacy-member@example.test',
                    'password':'legacy-password','company_code':code})
                assert legacy.status_code == 201 and legacy.json()['account_status'] == 'PENDING'
    asyncio.run(run())

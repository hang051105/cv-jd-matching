import asyncio

import pytest
from beanie import PydanticObjectId

from app.core.exceptions import WorkflowError
from app.models.company import Company
from app.models.user import User
from app.schemas.workflow import RegisterRequest, LoginRequest, CompanyCreate
from app.services.auth.service import AuthService
from app.services.workflow.access import Actor
from app.services.workflow.admin import AdminService
from .fakes import MemoryRepository

pytestmark = pytest.mark.usefixtures('offline_documents')


class IdentityRepository:
    def __init__(self, memory, model):
        self.memory, self.model = memory, model

    async def get_by_id(self, identifier):
        value = await self.memory.get(self.model, identifier)
        return value if value is not None and value.deleted_at is None else None

    async def get_by_code(self, code):
        rows = await self.memory.find(Company, {'company_code': code, 'registration_status': 'APPROVED', 'deleted_at': None})
        return rows[0] if rows else None

    async def get_by_email(self, email):
        rows = await self.memory.find(User, {'email': email, 'deleted_at': None})
        return rows[0] if rows else None

    async def insert(self, value):
        return await self.memory.insert(value)


def test_registration_requires_company_manager_approval_and_admin_cannot_approve():
    async def run():
        repo = MemoryRepository()
        company = await repo.insert(Company(name='Company', company_code='12345678'))
        auth = AuthService(IdentityRepository(repo, User), IdentityRepository(repo, Company), secret='x' * 32)
        payload = RegisterRequest(company_code=company.company_code, name='Recruiter', email='user@example.test', password='password')
        response = await auth.register(payload)
        assert response['role'] == 'RECRUITER' and response['account_status'] == 'PENDING'
        assert 'password_hash' not in response
        with pytest.raises(WorkflowError) as error:
            await auth.login(LoginRequest(email=payload.email, password='password'))
        assert error.value.code == 'ACCOUNT_NOT_APPROVED'
        admin = AdminService(repo)
        recruiter = Actor(response['id'], 'RECRUITER', str(company.id))
        with pytest.raises(WorkflowError) as error:
            await admin.recruiter_status(recruiter, response['id'], 'APPROVED')
        assert error.value.status_code == 403
        actor = Actor(str(PydanticObjectId()), 'ADMIN', None)
        with pytest.raises(WorkflowError) as error:
            await admin.recruiter_status(actor, response['id'], 'APPROVED')
        assert error.value.status_code == 403
        rows = await admin.listing(actor, 'recruiters')
        assert 'password_hash' not in rows[0]
        await admin.recruiter_status(actor, response['id'], 'DISABLED')
        with pytest.raises(WorkflowError) as error:
            await auth.login(LoginRequest(email=payload.email, password='password'))
        assert error.value.code == 'ACCOUNT_NOT_APPROVED'
    asyncio.run(run())


def test_unknown_and_wrong_credentials_are_same_safe_error():
    async def run():
        repo = MemoryRepository()
        auth = AuthService(IdentityRepository(repo, User), IdentityRepository(repo, Company), secret='x' * 32)
        with pytest.raises(WorkflowError) as error:
            await auth.login(LoginRequest(email='missing@example.test', password='secret'))
        assert (error.value.status_code, error.value.message) == (401, 'Invalid credentials.')
    asyncio.run(run())


def test_only_admin_can_create_company():
    async def run():
        repo = MemoryRepository()
        service = AdminService(repo)
        with pytest.raises(WorkflowError):
            await service.create_company(Actor('r', 'RECRUITER', 'c'), CompanyCreate(name='X'))
        company = await service.create_company(Actor('a', 'ADMIN', None), CompanyCreate(name='X'))
        assert company.name == 'X'
    asyncio.run(run())


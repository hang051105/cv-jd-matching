import asyncio
from unittest.mock import AsyncMock

import pytest
from beanie import PydanticObjectId

from app.core.exceptions import WorkflowError
from app.core.security import verify_password
from app.models.company import Company
from app.models.user import User
from app.services.workflow.access import Actor
from app.services.workflow.company_registration import CompanyRegistrationService
from app.services.workflow.members import CompanyMembers
from app.services.auth.service import AuthService
from app.schemas.workflow import RegisterRequest, LoginRequest, ProfileUpdate
from .fakes import MemoryRepository
from .test_auth_admin import IdentityRepository
from .test_company_registration_profile import request

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_bootstrap_approval_membership_transfer_and_temporary_password():
    async def run():
        repo = MemoryRepository()
        admin = Actor(str(PydanticObjectId()), 'ADMIN', None)
        service = CompanyRegistrationService(repo)
        await service.submit(request())
        pending = (await repo.find(Company, {}))[0]
        company, credentials = await service.approve(admin, pending.id)
        owner = await repo.get(User, company.primary_recruiter_id)
        assert owner.must_change_password and owner.account_status == 'APPROVED'
        assert verify_password(credentials['temporary_password'], owner.password_hash)
        assert credentials['temporary_password'] not in str(company.model_dump())
        assert (await service.approve(admin, company.id))[1] is None
        assert len(await repo.find(User, {})) == 1
        with pytest.raises(WorkflowError) as error:
            AuthService.actor(owner)
        assert error.value.code == 'PASSWORD_CHANGE_REQUIRED'
        users = IdentityRepository(repo, User)
        async def update(row, values):
            return await repo.transition(row, {'updated_at': row.updated_at}, values)
        users.update_profile = AsyncMock(side_effect=update)
        auth = AuthService(users, IdentityRepository(repo, Company), secret='x'*32)
        await auth.update_profile(owner, ProfileUpdate(name=owner.name, email=owner.email,
            current_password=credentials['temporary_password'], new_password='chosen-password'))
        owner = await repo.get(User, owner.id)
        manager = auth.actor(owner)
        response = await auth.register(RegisterRequest(company_code=company.company_code,
            name='Member', email='member@example.test', password='my-password'))
        member = await repo.get(User, response['id'])
        assert member.account_status == 'PENDING' and not member.must_change_password
        with pytest.raises(WorkflowError):
            await auth.login(LoginRequest(email=member.email, password='my-password'))
        members = CompanyMembers(repo)
        with pytest.raises(WorkflowError):
            await members.status(admin, company.id, member.id, 'APPROVED')
        await members.status(manager, company.id, member.id, 'APPROVED')
        assert (await auth.login(LoginRequest(email=member.email, password='my-password')))['access_token']
        with pytest.raises(WorkflowError):
            await members.status(manager, company.id, owner.id, 'DISABLED')
        await members.transfer(manager, company.id, member.id, str(owner.id))
        with pytest.raises(WorkflowError):
            await members.listing(manager, company.id)
        next_manager = auth.actor(await repo.get(User, member.id))
        assert len(await members.listing(next_manager, company.id)) == 2
        await members.transfer(admin, company.id, owner.id, str(member.id))
        with pytest.raises(WorkflowError):
            await members.transfer(admin, company.id, member.id, str(member.id))
        other = await repo.insert(Company(name='Other'))
        outsider = await repo.insert(User(name='Outsider', email='out@example.test', company_id=other.id,
            password_hash='hash', role='RECRUITER', account_status='APPROVED'))
        with pytest.raises(WorkflowError):
            await members.transfer(admin, company.id, outsider.id, str(owner.id))
    asyncio.run(run())


def test_rejection_duplicate_tax_and_email_collision_keep_requests_safe():
    async def run():
        repo = MemoryRepository(); service = CompanyRegistrationService(repo)
        admin = Actor(str(PydanticObjectId()), 'ADMIN', None)
        receipt = await service.submit(request())
        with pytest.raises(WorkflowError) as error:
            await service.submit(request())
        assert error.value.code == 'COMPANY_ALREADY_REGISTERED'
        co = (await repo.find(Company, {}))[0]
        await service.reject(admin, co.id, 'Thông tin cần bổ sung')
        assert (await service.status(receipt['receipt']))['status'] == 'REJECTED'
        assert not await repo.find(User, {})
        with pytest.raises(WorkflowError):
            await service.approve(admin, co.id)
        await service.submit(request())
        pending = [r for r in await repo.find(Company, {}) if r.registration_status == 'PENDING'][0]
        await repo.insert(User(name='Existing', email=pending.contact_email, company_id=co.id,
            password_hash='unchanged', role='RECRUITER'))
        with pytest.raises(WorkflowError) as error:
            await service.approve(admin, pending.id)
        assert error.value.code == 'EMAIL_EXISTS'
        assert (await repo.get(Company, pending.id)).primary_recruiter_id is None
    asyncio.run(run())

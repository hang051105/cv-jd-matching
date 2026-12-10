import asyncio
from hashlib import sha256
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from pymongo.errors import DuplicateKeyError

from app.core.exceptions import WorkflowError
from app.core.security import hash_password, verify_password
from app.models.company import Company
from app.models.user import User
from app.schemas.workflow import CompanyRegistrationRequest, ProfileUpdate, RegisterRequest
from app.services.workflow.access import Actor
from app.services.workflow.company_registration import CompanyRegistrationService
from app.services.workflow.admin import AdminService
from app.services.auth.service import AuthService
from .fakes import MemoryRepository
from .test_auth_admin import IdentityRepository

pytestmark = pytest.mark.usefixtures('offline_documents')
ADMIN = Actor('a'*24, 'ADMIN', None)


def request():
    return CompanyRegistrationRequest(tax_number='0012345678', address='123 Đường thử nghiệm', name='Công ty thử nghiệm', contact_name='An',
        contact_email='an@example.test', contact_phone='0901234567', note='Tuyển dụng IT', website='https://example.test', industry='Tài chính', company_size='51-200', contact_position='HR Manager')


def test_request_approval_receipt_and_recruiter_registration_preserve_internal_id():
    async def run():
        repo = MemoryRepository()
        service = CompanyRegistrationService(repo)
        receipt = await service.submit(request())
        pending = (await repo.find(Company, {}))[0]
        assert pending.company_code is None and pending.registration_status == 'PENDING'
        assert pending.tax_number == '0012345678'
        assert pending.address == '123 Đường thử nghiệm'
        assert pending.website == 'https://example.test'
        assert pending.industry == 'Tài chính' and pending.company_size == '51-200'
        assert pending.contact_position == 'HR Manager'
        assert Company.model_validate(pending.model_dump()).tax_number == '0012345678'
        assert pending.receipt_hash == sha256(receipt['receipt'].encode()).hexdigest()
        assert receipt['receipt'] not in str(pending.model_dump())
        assert await service.status(receipt['receipt']) == {'status': 'PENDING', 'company_code': None, 'rejection_reason': None}
        approved, credentials = await service.approve(ADMIN, pending.id)
        assert credentials and len(credentials['temporary_password']) == 16
        assert len(approved.company_code) == 8 and approved.company_code.isascii() and approved.company_code.isdigit()
        assert approved.id == pending.id
        assert (await service.approve(ADMIN, pending.id))[0].company_code == approved.company_code
        assert await service.status(receipt['receipt']) == {'status': 'APPROVED', 'company_code': approved.company_code, 'rejection_reason': None}
        listing = await AdminService(repo).listing(ADMIN, 'companies')
        assert 'receipt_hash' not in listing[0]
        assert listing[0]['tax_number'] == '0012345678'
        assert listing[0]['address'] == '123 Đường thử nghiệm'
        assert listing[0]['website'] == pending.website and listing[0]['industry'] == pending.industry
        assert listing[0]['company_size'] == pending.company_size
        assert listing[0]['contact_position'] == pending.contact_position
        auth = AuthService(IdentityRepository(repo, User), IdentityRepository(repo, Company), secret='x'*32)
        result = await auth.register(RegisterRequest(company_code=approved.company_code,
            name='Nhà tuyển dụng', email='hr@example.test', password='secret-password'))
        assert result['company_id'] == str(pending.id)
        assert result['account_status'] == 'PENDING'
    asyncio.run(run())


def test_legacy_company_can_receive_code_without_identity_change_and_admin_required():
    async def run():
        repo = MemoryRepository()
        legacy = await repo.insert(Company(name='Existing'))
        assert legacy.address is None
        assert legacy.website is None and legacy.industry is None
        assert legacy.company_size is None and legacy.contact_position is None
        service = CompanyRegistrationService(repo)
        with pytest.raises(WorkflowError) as error:
            await service.approve(Actor('r', 'RECRUITER', str(legacy.id)), legacy.id)
        assert error.value.status_code == 403
        assert (await service.approve(ADMIN, legacy.id))[0].id == legacy.id
        with pytest.raises(WorkflowError):
            await service.status('invalid-secret')
    asyncio.run(run())


def test_collision_retries_and_repeated_approval_does_not_rotate(monkeypatch):
    async def run():
        repo = MemoryRepository()
        company = await repo.insert(Company(name='A'))
        original = repo.transition
        repo.transition = AsyncMock(side_effect=[DuplicateKeyError('collision'), None])
        async def transition(document, expected, values):
            if repo.transition.await_count == 1:
                raise DuplicateKeyError('collision')
            return await original(document, expected, values)
        repo.transition.side_effect = transition
        codes = iter(['12345678', '23456789'])
        monkeypatch.setattr('app.services.workflow.company_registration.new_company_code', lambda: next(codes))
        service = CompanyRegistrationService(repo)
        result, credentials = await service.approve(ADMIN, company.id)
        assert result.company_code == '23456789'
        assert (await service.approve(ADMIN, company.id))[0].company_code == '23456789'
        assert repo.transition.await_count == 2
    asyncio.run(run())


def test_code_index_and_pending_invariant():
    index = Company.Settings.indexes[0].document
    assert index['unique'] and index['partialFilterExpression'] == {'company_code': {'$type': 'string'}}
    with pytest.raises(ValidationError):
        Company(name='Unapproved', registration_status='PENDING', company_code='12345678')


@pytest.mark.parametrize('code', ['a'*24, '1234567', '123456789', '１２３４５６７８'])
def test_registration_accepts_only_eight_ascii_digits(code):
    with pytest.raises(ValidationError):
        RegisterRequest(company_code=code, name='A', email='a@example.test', password='secret-password')


def test_unknown_and_pending_company_not_accepted_for_registration():
    async def run():
        companies = AsyncMock()
        companies.get_by_code.return_value = None
        users = AsyncMock()
        auth = AuthService(users, companies, secret='x'*32)
        with pytest.raises(WorkflowError) as error:
            await auth.register(RegisterRequest(company_code='12345678', name='A', email='a@b.test', password='secret-password'))
        assert error.value.code == 'COMPANY_NOT_FOUND'
        users.insert.assert_not_called()
    asyncio.run(run())


@pytest.mark.parametrize('role', ['ADMIN', 'RECRUITER'])
def test_self_profile_password_verification_and_privileges_preserved(role):
    async def run():
        repo = MemoryRepository()
        company = await repo.insert(Company(name='A'))
        user = await repo.insert(User(name='Old', email='old@example.test', password_hash=hash_password('old-password'),
            company_id=company.id if role=='RECRUITER' else None, role=role, account_status='APPROVED'))
        users = IdentityRepository(repo, User)
        async def update(row, values):
            return await repo.transition(row, {'updated_at': row.updated_at}, values)
        users.update_profile = AsyncMock(side_effect=update)
        auth = AuthService(users, IdentityRepository(repo, Company), secret='x'*32)
        with pytest.raises(WorkflowError) as error:
            await auth.update_profile(user, ProfileUpdate(name='New', email='new@example.test', current_password='wrong'))
        assert error.value.code == 'CURRENT_PASSWORD_INVALID'
        users.update_profile.assert_not_called()
        response = await auth.update_profile(user, ProfileUpdate(name='New', email='new@example.test',
            current_password='old-password', new_password='new-password'))
        stored = await repo.get(User, user.id)
        assert stored.name == 'New' and stored.email == 'new@example.test'
        assert verify_password('new-password', stored.password_hash)
        assert stored.company_id == user.company_id and stored.role == user.role
        assert stored.account_status == 'APPROVED' and 'password_hash' not in response
    asyncio.run(run())


def test_profile_cannot_change_own_role_or_company():
    for key, value in [('role','ADMIN'), ('account_status','APPROVED'), ('company_id','a'*24)]:
        with pytest.raises(ValidationError):
            ProfileUpdate(name='Name', email='user@example.test', **{key:value})




@pytest.mark.parametrize('field,value', [
    ('website','javascript:alert(1)'), ('website','ftp://example.test'),
    ('website','https://user:secret@example.test'), ('website','not a URL'),
    ('industry','x'*151), ('contact_position','x'*151), ('company_size','unknown'),
    ('address','   '), ('address','x'*501),
])
def test_registration_new_fields_validation(field,value):
    payload = request().model_dump() | {field:value}
    with pytest.raises(ValidationError):
        CompanyRegistrationRequest(**payload)


def test_registration_optional_fields_trim_and_blank_become_none():
    payload = request().model_dump()
    for field in ('website','industry','company_size','contact_position'):
        payload[field] = '  '
    validated = CompanyRegistrationRequest(**payload)
    assert all(getattr(validated,field) is None for field in ('website','industry','company_size','contact_position'))
    for field in ('website','industry','company_size','contact_position'):
        payload.pop(field)
    assert CompanyRegistrationRequest(**payload).website is None


@pytest.mark.parametrize('size',['1-10','11-50','51-200','201-500','501-1000','1000+'])
def test_supported_company_sizes(size):
    assert CompanyRegistrationRequest(**(request().model_dump() | {'company_size':size})).company_size == size

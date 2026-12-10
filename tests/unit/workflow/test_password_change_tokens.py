import asyncio
from unittest.mock import AsyncMock

import jwt
import pytest

from app.core.exceptions import WorkflowError
from app.core.security import hash_password, issue_token
from app.models.user import User
from app.models.company import Company
from app.schemas.workflow import LoginRequest, ProfileUpdate
from app.services.auth.service import AuthService
from .fakes import MemoryRepository
from .test_auth_admin import IdentityRepository

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_password_change_revokes_old_and_legacy_tokens_without_revoking_name_changes():
    async def run():
        repo = MemoryRepository()
        co = await repo.insert(Company(name='Company'))
        user = await repo.insert(User(name='Owner', email='owner@example.test', company_id=co.id,
            role='RECRUITER', account_status='APPROVED', password_hash=hash_password('old-password')))
        users = IdentityRepository(repo, User)
        async def update(row, values):
            return await repo.transition(row, {'updated_at': row.updated_at, 'password_hash': row.password_hash}, values)
        users.update_profile = AsyncMock(side_effect=update)
        auth = AuthService(users, IdentityRepository(repo, Company), secret='x'*32)
        token = (await auth.login(LoginRequest(email=user.email, password='old-password')))['access_token']
        payload = jwt.decode(token, 'x'*32, algorithms=['HS256'], audience='cv-jd-api')
        payload.pop('token_version', None)
        legacy = jwt.encode(payload, 'x'*32, algorithm='HS256')
        assert (await auth.current_user(legacy)).id == user.id
        await auth.update_profile(user, ProfileUpdate(name='Renamed', email=user.email))
        renamed = await auth.current_user(token)
        await auth.update_profile(renamed, ProfileUpdate(name='Renamed', email=user.email,
            current_password='old-password', new_password='new-password'))
        for old in (token, legacy):
            with pytest.raises(WorkflowError) as error:
                await auth.current_user(old)
            assert error.value.status_code == 401
        new = (await auth.login(LoginRequest(email=user.email, password='new-password')))['access_token']
        assert (await auth.current_user(new)).id == user.id
        assert (await repo.get(User, user.id)).token_version == 1
    asyncio.run(run())

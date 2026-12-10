"""One primary recruiter per company; approvals are never delegated to ADMIN."""
from contextlib import asynccontextmanager
from .coordination import writer_token

from app.core.exceptions import require
from app.models.company import Company
from app.models.user import User
from app.models.base import utc_now
from app.repositories.base import object_id
from .access import require_admin, require_recruiter
from app.services.auth.service import public_user


class CompanyMembers:
    def __init__(self, repository):
        self.repo = repository

    async def company(self, actor, company_id):
        row = await self.repo.get(Company, company_id)
        require(row is not None and row.deleted_at is None and row.registration_status == 'APPROVED',
            'NOT_FOUND', 'Company not found.', 404)
        if actor.role != 'ADMIN':
            require_recruiter(actor)
            require(actor.company_id == str(row.id) and actor.id == str(row.primary_recruiter_id),
                'FORBIDDEN', 'Company manager access required.', 403)
        return row

    @asynccontextmanager
    async def guard(self, actor, company_id):
        row = await self.company(actor, company_id)
        token = writer_token()
        locked = await self.repo.transition(row, {'management_token': None, 'primary_recruiter_id': row.primary_recruiter_id,
            'registration_status': 'APPROVED', 'deleted_at': None}, {'management_token': token})
        try:
            yield locked
        finally:
            await self.repo.transition(locked, {'management_token': token}, {'management_token': None})

    async def listing(self, actor, company_id, *, search='', offset=0, limit=50):
        await self.company(actor, company_id)
        # Search occurs server-side, before pagination. Escape user-controlled regex.
        import re
        query = {'company_id': object_id(company_id), 'role': 'RECRUITER', 'deleted_at': None}
        if search:
            query['$or'] = [{key: {'$regex': re.escape(search), '$options': 'i'}} for key in ('name', 'email')]
        rows = await self.repo.find(User, query, offset=offset, limit=limit)
        return [public_user(row) for row in rows]

    async def status(self, actor, company_id, user_id, status):
        require(actor.role != 'ADMIN' or status == 'DISABLED', 'FORBIDDEN', 'ADMIN cannot approve company membership.', 403)
        require(status in ('APPROVED', 'REJECTED', 'DISABLED'), 'INVALID_STATUS', 'Unsupported member action.', 422)
        async with self.guard(actor, company_id) as company:
            user = await self.repo.get(User, user_id)
            require(user is not None and user.deleted_at is None and user.role == 'RECRUITER'
                and user.company_id == company.id, 'NOT_FOUND', 'Member not found.', 404)
            require(user.id != company.primary_recruiter_id, 'PRIMARY_TRANSFER_REQUIRED', 'Transfer management before disabling the manager.')
            require(status != 'REJECTED' or user.account_status == 'PENDING', 'INVALID_STATE', 'Only pending members can be rejected.')
            return public_user(await self.repo.transition(user, {'account_status': user.account_status, 'deleted_at': None},
                {'account_status': status, 'status_changed_by': actor.id,
                 'token_version': user.token_version + 1}))

    async def transfer(self, actor, company_id, target_id, expected_primary_id):
        async with self.guard(actor, company_id) as company:
            current = str(company.primary_recruiter_id) if company.primary_recruiter_id else None
            require(current == expected_primary_id, 'STATE_CONFLICT', 'Company manager changed; reload.')
            target = await self.repo.get(User, target_id)
            require(target is not None and target.deleted_at is None and target.role == 'RECRUITER'
                and target.company_id == company.id and target.account_status == 'APPROVED'
                and not target.must_change_password, 'INVALID_MANAGER', 'Choose an approved, initialized member of this company.', 422)
            updated = await self.repo.transition(company, {'management_token': company.management_token,
                'primary_recruiter_id': company.primary_recruiter_id},
                {'primary_recruiter_id': target.id, 'primary_changed_by': actor.id, 'primary_changed_at': utc_now()})
            return {'primary_recruiter_id': str(updated.primary_recruiter_id)}

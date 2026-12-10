"""Company decisions and one-time temporary credentials; never sends email."""
import asyncio
from uuid import uuid4
from hashlib import sha256
from secrets import randbelow, token_urlsafe

from pymongo.errors import DuplicateKeyError

from app.core.exceptions import WorkflowError, require
from app.models.company import Company
from app.models.user import User
from app.models.base import utc_now
from beanie import PydanticObjectId
from app.core.security import hash_password
from .access import require_admin


def new_company_code():
    return str(10_000_000 + randbelow(90_000_000))


class CompanyRegistrationService:
    def __init__(self, repository):
        self.repo = repository

    async def submit(self, payload):
        duplicates = await self.repo.find(Company, {'tax_number': payload.tax_number, 'deleted_at': None}, limit=100)
        require(not any(row.registration_status in ('PENDING', 'APPROVED') for row in duplicates),
            'COMPANY_ALREADY_REGISTERED', 'Company is already registered or awaiting review.', 409)
        receipt = token_urlsafe(32)
        await self.repo.insert(Company(name=payload.name, registration_status='PENDING',
            tax_number=payload.tax_number, address=payload.address or None, contact_name=payload.contact_name, contact_email=payload.contact_email,
            contact_phone=payload.contact_phone, registration_note=payload.note,
            website=payload.website, industry=payload.industry, company_size=payload.company_size,
            contact_position=payload.contact_position,
            receipt_hash=sha256(receipt.encode()).hexdigest()))
        return {'status': 'PENDING', 'receipt': receipt}

    async def status(self, receipt):
        rows = await self.repo.find(Company, {'receipt_hash': sha256(receipt.encode()).hexdigest(),
            'deleted_at': None}, limit=2)
        require(len(rows) == 1, 'REGISTRATION_NOT_FOUND', 'Registration not found.', 404)
        row = rows[0]
        return {'status': row.registration_status, 'company_code': row.company_code,
            'rejection_reason': row.rejection_reason}

    async def approve(self, actor, identifier):
        require_admin(actor)
        row = await self.repo.get(Company, identifier)
        require(row is not None and row.deleted_at is None, 'NOT_FOUND', 'Company not found.', 404)
        require(row.registration_status != 'REJECTED', 'INVALID_STATE', 'Rejected requests cannot be approved.')
        if row.registration_status == 'PENDING':
            require(row.provisioning_token is None and row.primary_recruiter_id is None,
                'PROVISIONING_INCOMPLETE', 'Inspect the exact company and reserved user IDs before recovery.')
            require(bool(row.contact_name and row.contact_email), 'REPRESENTATIVE_REQUIRED', 'Representative details are required.', 422)
            existing = await self.repo.find(User, {'email': row.contact_email}, limit=1)
            require(not existing, 'EMAIL_EXISTS', 'Account already exists.', 409)
            reserved, token = PydanticObjectId(), uuid4().hex
            claimed = await self.repo.transition(row, {'registration_status': 'PENDING', 'deleted_at': None,
                'provisioning_token': None, 'primary_recruiter_id': None},
                {'provisioning_token': token, 'primary_recruiter_id': reserved})
            password = token_urlsafe(12)  # 16 random URL-safe characters, never persisted in plaintext.
            try:
                await self.repo.insert(User(id=reserved, company_id=row.id, name=row.contact_name,
                    email=row.contact_email, password_hash=await asyncio.to_thread(hash_password, password),
                    role='RECRUITER', account_status='APPROVED', must_change_password=True))
            except Exception as exc:
                # An uncertain insert acknowledgement may still have created the user.
                if await self.repo.get(User, reserved) is None:
                    await self.repo.transition(claimed, {'provisioning_token': token},
                        {'provisioning_token': None, 'primary_recruiter_id': None})
                if isinstance(exc, DuplicateKeyError) or (isinstance(exc, WorkflowError) and exc.code == 'VERSION_CONFLICT'
                        and await self.repo.find(User, {'email':row.contact_email}, limit=1)):
                    raise WorkflowError('EMAIL_EXISTS', 'Account already exists.', 409) from exc
                raise
            for _ in range(10):
                try:
                    approved = await self.repo.transition(claimed, {'registration_status': 'PENDING',
                        'provisioning_token': token, 'primary_recruiter_id': reserved, 'deleted_at': None},
                        {'company_code': new_company_code(), 'registration_status': 'APPROVED',
                         'provisioning_token': None, 'decision_by': actor.id, 'decision_at': utc_now(),
                         'primary_changed_by': actor.id, 'primary_changed_at': utc_now()})
                    return approved, {'email': row.contact_email, 'temporary_password': password}
                except DuplicateKeyError:
                    continue
            raise WorkflowError('PROVISIONING_INCOMPLETE', 'Account was reserved; inspect company and user IDs before recovery.')
        for _ in range(10):
            row = await self.repo.get(Company, identifier)
            require(row is not None and row.deleted_at is None, 'NOT_FOUND', 'Company not found.', 404)
            if row.company_code:
                return row, None  # Repeated approval never rotates a code or password.
            try:
                # Null also matches missing company_code in legacy Mongo documents.
                updated = await self.repo.transition(row, {'company_code': None, 'deleted_at': None},
                    {'company_code': new_company_code(), 'registration_status': 'APPROVED'})
                return updated, None
            except DuplicateKeyError:
                continue  # Unique index is authoritative under concurrent issuance.
            except WorkflowError as exc:
                if exc.code != 'STATE_CONFLICT':
                    raise
        raise WorkflowError('COMPANY_CODE_CONFLICT', 'Please retry issuing the company code.')

    async def reject(self, actor, identifier, reason):
        require_admin(actor)
        row = await self.repo.get(Company, identifier)
        require(row is not None and row.deleted_at is None, 'NOT_FOUND', 'Company not found.', 404)
        return await self.repo.transition(row, {'registration_status': 'PENDING', 'provisioning_token': None,
            'primary_recruiter_id': None, 'deleted_at': None},
            {'registration_status': 'REJECTED', 'rejection_reason': reason,
             'decision_by': actor.id, 'decision_at': utc_now()})

    async def create(self, actor, payload):
        require_admin(actor)
        for _ in range(10):
            try:
                return await self.repo.insert(Company(name=payload.name, company_code=new_company_code()))
            except DuplicateKeyError:
                continue
            except WorkflowError as exc:
                if exc.code != 'VERSION_CONFLICT':
                    raise
        raise WorkflowError('COMPANY_CODE_CONFLICT', 'Please retry creating the company.')


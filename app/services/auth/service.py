import asyncio

from bson.errors import InvalidId

from pymongo.errors import DuplicateKeyError

from app.core.exceptions import WorkflowError, require
from app.core.security import hash_password, verify_password, issue_token, token_payload
from app.models.user import User
from app.services.workflow.access import Actor


def public_user(user):
    return {'id': str(user.id), 'company_id': str(user.company_id) if user.company_id else None,
        'name': user.name, 'email': user.email, 'role': user.role.value, 'account_status': user.account_status.value,
        'must_change_password': user.must_change_password}


class AuthService:
    def __init__(self, users, companies, *, secret, token_minutes=60, max_parallel_verifications=4):
        self.users, self.companies = users, companies
        self.secret, self.token_minutes = secret, token_minutes
        self._verification_slots=asyncio.Semaphore(max_parallel_verifications)

    async def register(self, request):
        company = await self.companies.get_by_code(request.company_code)
        require(company is not None,
            'COMPANY_NOT_FOUND', 'Company not found.', 404)
        password_hash = await asyncio.to_thread(hash_password, request.password.get_secret_value())
        user = User(company_id=company.id, name=request.name, email=request.email,
            password_hash=password_hash, role='RECRUITER', account_status='PENDING')
        try:
            return public_user(await self.users.insert(user))
        except DuplicateKeyError as exc:
            raise WorkflowError('EMAIL_EXISTS', 'Email is already registered.') from exc

    async def login(self, request):
        user = await self.users.get_by_email(request.email)
        # The dummy hash path keeps unknown-email verification work comparable.
        dummy = 'scrypt-v1$' + '00' * 16 + '$' + '00' * 64
        # The supported deployment has one kernel-owned backend writer. Bound
        # expensive scrypt work even when requests arrive from many different IPs.
        require(not self._verification_slots.locked(),'AUTHENTICATION_BUSY','Please retry later.',503)
        await self._verification_slots.acquire()
        operation=asyncio.create_task(asyncio.to_thread(verify_password,request.password.get_secret_value(),user.password_hash if user else dummy))
        def finished(future):
            self._verification_slots.release()
            if not future.cancelled():future.exception()  # Retrieve failures after a disconnected client.
        operation.add_done_callback(finished)
        # Client cancellation must not return the native scrypt capacity slot
        # until the actual thread finishes its work.
        valid=await asyncio.shield(operation)
        require(user is not None and valid, 'INVALID_CREDENTIALS', 'Invalid credentials.', 401)
        require(user.account_status == 'APPROVED', 'ACCOUNT_NOT_APPROVED', 'Account is not approved.', 403)
        await self.require_company(user)
        return {'access_token': issue_token(user.id, self.secret, self.token_minutes, user.token_version), 'token_type': 'bearer'}

    async def update_profile(self, user, payload):
        values = {'name': payload.name, 'email': payload.email}
        if payload.email != user.email or payload.new_password is not None:
            valid = payload.current_password is not None and await asyncio.to_thread(
                verify_password, payload.current_password.get_secret_value(), user.password_hash)
            require(valid, 'CURRENT_PASSWORD_INVALID', 'Current password is required and must be correct.', 422)
        if payload.new_password is not None:
            require(payload.new_password.get_secret_value() != payload.current_password.get_secret_value(),
                'PASSWORD_UNCHANGED', 'Choose a different password.', 422)
            values['password_hash'] = await asyncio.to_thread(hash_password, payload.new_password.get_secret_value())
            values['token_version'] = user.token_version + 1
            values['must_change_password'] = False
        require(not user.must_change_password or payload.new_password is not None,
            'PASSWORD_CHANGE_REQUIRED', 'Change the temporary password first.', 403)
        try:
            return public_user(await self.users.update_profile(user, values))
        except DuplicateKeyError as exc:
            raise WorkflowError('EMAIL_EXISTS', 'Email is already registered.') from exc

    async def current_user(self, token):
        import jwt
        try:
            claims = token_payload(token, self.secret)
            user = await self.users.get_by_id(claims['sub'])
        except (jwt.InvalidTokenError, InvalidId, ValueError, TypeError) as exc:
            raise WorkflowError('UNAUTHENTICATED', 'Authentication required.', 401) from exc
        require(user is not None and user.deleted_at is None, 'UNAUTHENTICATED', 'Authentication required.', 401)
        require(claims.get('token_version', 0) == user.token_version, 'UNAUTHENTICATED', 'Authentication required.', 401)
        require(user.account_status == 'APPROVED', 'ACCOUNT_NOT_APPROVED', 'Account is not approved.', 403)
        await self.require_company(user)
        return user

    async def require_company(self, user):
        if user.role == 'RECRUITER':
            company = await self.companies.get_by_id(user.company_id)
            require(company is not None and company.registration_status == 'APPROVED',
                'COMPANY_NOT_FOUND', 'Company is unavailable.', 403)

    @staticmethod
    def actor(user):
        require(not user.must_change_password, 'PASSWORD_CHANGE_REQUIRED', 'Change the temporary password first.', 403)
        return Actor(str(user.id), user.role.value, str(user.company_id) if user.company_id else None)

    async def user_view(self, user):
        company = await self.companies.get_by_id(user.company_id) if user.company_id else None
        return public_user(user) | {'is_primary_recruiter': bool(company and company.primary_recruiter_id == user.id)}

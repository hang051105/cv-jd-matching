from app.core.exceptions import require
from app.models.user import User
from app.models.company import Company
from app.models.job import Job
from app.models.candidate import Candidate
from app.models.application import Application
from app.models.taxonomy import TaxonomyVersion
from .access import require_admin
from .company_registration import CompanyRegistrationService


class AdminService:
    def __init__(self, repository):
        self.repo = repository

    async def pending_approvals(self, actor):
        require_admin(actor)
        count = await self.repo.count(Company, {'deleted_at': None, 'registration_status': 'PENDING'})
        return {'pending_companies': count}

    async def dashboard(self, actor):
        require_admin(actor)
        companies = await self.repo.company_statistics()
        return {'companies': companies, 'totals': {'companies': len(companies),
            **{key: sum(row[key] for row in companies) for key in
                ('jobs', 'open_jobs', 'recruiters', 'pending_recruiters')}}}

    async def listing(self, actor, resource, *, offset=0, limit=50):
        require_admin(actor)
        model = {'recruiters': User, 'companies': Company, 'jobs': Job, 'candidates': Candidate,
            'applications': Application, 'taxonomy': TaxonomyVersion}[resource]
        query = {'deleted_at': None} if hasattr(model, 'model_fields') and 'deleted_at' in model.model_fields else {}
        if resource == 'recruiters':
            query['role'] = 'RECRUITER'
        rows = await self.repo.find(model, query, offset=offset, limit=limit)
        result = []
        companies = {}
        for row in rows:
            item = row.model_dump(mode='json', exclude={'password_hash', 'receipt_hash', 'management_token', 'provisioning_token', 'update_token_hash', 'tracking_token_hash'})
            if resource in ('recruiters', 'jobs') and row.company_id is not None:
                key = str(row.company_id)
                if key not in companies:
                    companies[key] = await self.repo.get(Company, row.company_id)
                company = companies[key]
                item['company_code'] = company.company_code if company else None
                item['company_name'] = company.name if company else None
            result.append(item)
        return result

    async def create_company(self, actor, payload):
        return await CompanyRegistrationService(self.repo).create(actor, payload)

    async def recruiter_status(self, actor, identifier, status):
        require_admin(actor)
        require(status in ('APPROVED', 'DISABLED'), 'INVALID_STATUS', 'Unsupported account action.', 422)
        user = await self.repo.get(User, identifier)
        require(user is not None and user.deleted_at is None and user.role == 'RECRUITER',
            'NOT_FOUND', 'Recruiter not found.', 404)
        from .members import CompanyMembers
        return await CompanyMembers(self.repo).status(actor, user.company_id, user.id, status)


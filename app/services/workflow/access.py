from dataclasses import dataclass

from app.core.exceptions import require


@dataclass(frozen=True)
class Actor:
    id: str
    role: str
    company_id: str | None


def require_admin(actor):
    require(actor.role == 'ADMIN', 'FORBIDDEN', 'Admin access required.', 403)


def require_recruiter(actor):
    require(actor.role == 'RECRUITER', 'FORBIDDEN', 'Recruiter access required.', 403)
    require(actor.company_id is not None, 'FORBIDDEN', 'Recruiter company is required.', 403)


def authorize_company(actor, company_id):
    require_recruiter(actor)
    require(actor.company_id == str(company_id), 'FORBIDDEN', 'Company access denied.', 403)


def authorize_job(actor, job):
    require(job is not None and job.deleted_at is None, 'NOT_FOUND', 'Job not found.', 404)
    authorize_company(actor, job.company_id)
    return job

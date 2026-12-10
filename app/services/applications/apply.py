import asyncio
from .capabilities import issue, issue_update_code, valid

from app.core.exceptions import require, WorkflowError
from app.domain.candidate import CandidateProfile
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import Candidate
from app.models.document import StoredDocument
from app.services.workflow.coordination import job_guard
from app.services.workflow.identifiers import readable_code


class PublicApplyService:
    def __init__(self, repository, public_jobs, storage):
        self.repo, self.public_jobs, self.storage = repository, public_jobs, storage

    async def submit(self, slug, profile, content, filename, *, update_token=None, credentials=None):
        job, _ = await self.public_jobs.resolve(slug)
        async with job_guard(self.repo, job.id, wait_timeout=30):
            # Resolve again under the publication guard; pin this exact version.
            job, version = await self.public_jobs.resolve(slug)
            values = profile.model_dump()
            identity = profile.email.strip().lower()
            candidates = await self.repo.find(Candidate, {'normalized_email': identity}, limit=2)
            require(len(candidates) <= 1, 'CANDIDATE_IDENTITY_CONFLICT', 'Candidate identity is inconsistent.')
            candidate = candidates[0] if candidates else None
            apps = await self.repo.find(Application, {'job_id': job.id, 'candidate_id': candidate.id}, limit=2) if candidate else []
            require(len(apps) <= 1, 'APPLICATION_IDENTITY_CONFLICT', 'Application identity is inconsistent.')
            incomplete = bool(apps and apps[0].current_submission_id is None
                and not await self.repo.find(ApplicationSubmission, {'application_id': apps[0].id}, limit=1))
            if apps and not incomplete:
                require(valid(update_token, apps[0].update_token_hash), 'UPDATE_TOKEN_REQUIRED',
                    'Cần mã nộp lại CV của hồ sơ này. Liên hệ nhà tuyển dụng nếu đã mất mã.', 403)
            receipt = readable_code('HS', job.title)
            path, digest = await asyncio.to_thread(self.storage.save, content, cv=True, display_code=receipt)
            doc = await self.repo.insert(StoredDocument(document_type='CV', original_filename=filename,
                storage_path=path, file_hash=digest))
            if candidate is None:
                try:
                    candidate = await self.repo.insert(Candidate(**values))
                except WorkflowError as exc:
                    if exc.code != 'VERSION_CONFLICT':
                        raise
                    candidates = await self.repo.find(Candidate, {'normalized_email': identity}, limit=2)
                    require(len(candidates) == 1, 'CANDIDATE_IDENTITY_CONFLICT', 'Candidate identity is inconsistent.')
                    candidate = candidates[0]
            if apps:
                app = apps[0]
                if incomplete:
                    update_token, token_hash = issue_update_code()
                    app = await self.repo.transition(app, {'current_submission_id': None,
                        'update_token_hash': app.update_token_hash}, {'update_token_hash': token_hash})
            else:
                update_token, token_hash = issue_update_code()
                app = await self.repo.insert(Application(job_id=job.id, candidate_id=candidate.id,
                    update_token_hash=token_hash))
            if app.deleted_at is not None:
                app = await self.repo.transition(app, {'deleted_at': app.deleted_at}, {'deleted_at': None})
            tracking_token, tracking_hash = issue()
            submission = await self.repo.insert(ApplicationSubmission(application_id=app.id, receipt_code=receipt, tracking_token_hash=tracking_hash,
                version_number=await self.repo.next_version(ApplicationSubmission, 'application_id', app.id),
                job_version_id=version.id, cv_document_id=doc.id, submitted_profile=CandidateProfile(**values)))
            if credentials is not None:
                credentials.update(update_token=update_token, tracking_token=tracking_token)
            return submission

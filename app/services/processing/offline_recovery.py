"""Explicit-ID recovery, only after the operator stops all application writers.

No latest-record selection, lease takeover or published content mutation.
"""
from app.core.exceptions import require
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import CVExtraction
from app.models.company import Company
from app.models.user import User
from app.models.job import Job, JobVersion
from app.models.document import StoredDocument
from app.models.matching_result import MatchingResult
from app.services.workflow.coordination import job_guard
from app.services.jobs.review_validation import validate_interpretation, validate_positive_scoring_scope
from .snapshots import exact_matching, exact_scoring
from .engine_pipeline import RUNTIME_RESOLUTION_POLICY


class OfflineRecovery:
    def __init__(self, services):
        self.services = services
        self.repo = services.processor.repo

    async def scoring_config(self, job_id, target_id):
        """Repair only the inspected authoritative selection; never guess latest."""
        from app.models.scoring_config import ScoringConfig
        from .config_activation import repair_flags
        async with job_guard(self.repo, job_id) as job:
            require(str(job.active_scoring_config_id) == str(target_id),
                'SCORING_ACTIVATION_CONFLICT', 'Exact selected config ID differs from inspected state.')
            target = await self.repo.get(ScoringConfig, target_id)
            require(target is not None and target.job_id == job.id,
                'SCORING_CONFIG_UNAVAILABLE', 'Selected scoring config is unavailable.')
            await repair_flags(self.repo, job, target)
            await self.repo.transition(job, {'workflow_token': job.workflow_token}, {'ranking_ready': False})
        # Pending publication requires the separate exact target publication
        # recovery; a config repair must not publish content as a side effect.
        fresh = await self.repo.get(Job, job_id)
        if fresh.pending_publication_id is None and fresh.active_version_id:
            await self.services.processor.rematch_job(fresh.id, fresh.active_version_id)
        return await self.repo.get(Job, job_id)

    async def release_job(self, identifier, expected_token):
        require(bool(expected_token), 'EXPECTED_TOKEN_REQUIRED', 'An exact nonempty token is required.', 422)
        job = await self.repo.get(Job, identifier)
        require(job is not None and job.deleted_at is None, 'NOT_FOUND', 'Job not found.', 404)
        return await self.repo.transition(job, {'workflow_token': expected_token, 'deleted_at': None},
            {'workflow_token': None, 'ranking_ready': False,
             'workflow_error': {'stage':'RECOVERY', 'code':'RECOVERY_PENDING',
                 'message':'Writer stopped; verify publication and current results before ranking.'}})

    async def release_company(self, identifier, expected_token):
        require(bool(expected_token), 'EXPECTED_TOKEN_REQUIRED', 'An exact nonempty token is required.', 422)
        company = await self.repo.get(Company, identifier)
        require(company is not None and company.deleted_at is None, 'NOT_FOUND', 'Company not found.', 404)
        return await self.repo.transition(company, {'management_token': expected_token, 'deleted_at': None}, {'management_token': None})

    async def publication(self, job_id, target_id, expected_old_id):
        async with job_guard(self.repo, job_id) as job:
            target = await self.repo.get(JobVersion, target_id)
            expected = str(job.active_version_id) if job.active_version_id else None
            require(expected == expected_old_id, 'STATE_CONFLICT', 'Job pointer differs from the inspected state.')
            require(job.pending_publication_id in (None, target_id) or str(job.pending_publication_id) == str(target_id),
                'PUBLICATION_STATE_INVALID', 'Pending publication differs from the exact recovery target.')
            require(target is not None and target.job_id == job.id and target.deleted_at is None
                and target.status in ('CONFIRMED', 'PUBLISHED') and target.confirmed_by is not None
                and target.confirmed_at is not None, 'INVALID_RECOVERY_TARGET', 'An exact confirmed publication target is required.')
            published = await self.repo.find(JobVersion, {'job_id': job.id, 'status':'PUBLISHED'}, limit=3)
            require(all(row.id in (target.id, job.active_version_id) for row in published) and len(published) <= 1,
                'PUBLICATION_STATE_INVALID', 'Other published versions require inspection.')
            old = await self.repo.get(JobVersion, job.active_version_id) if job.active_version_id else None
            require(job.active_version_id is None or old is not None,
                'PUBLICATION_STATE_INVALID', 'Inspected old pointer references a missing version.')
            require(old is None or old.id == target.id or (old.job_id == job.id
                and old.status in ('PUBLISHED','SUPERSEDED') and old.version_number < target.version_number),
                'PUBLICATION_STATE_INVALID', 'Old version is not compatible with this target.')
            document = await self.repo.get(StoredDocument, target.source_document_id)
            require(document is not None and document.canonical_text is not None,
                'DOCUMENT_NOT_FOUND', 'Canonical JD unavailable.')
            validate_interpretation(target, document.id, document.canonical_text, ready=True)
            config = await self.repo.active_scoring(job.id)
            validate_positive_scoring_scope(target, config, config.importance_overrides)
            await self.services.processor.runtime.taxonomy(target.taxonomy_version)
            job = await self.repo.transition(job, {'workflow_token':job.workflow_token}, {'ranking_ready':False})
            if old is not None and old.id != target.id and old.status == 'PUBLISHED':
                await self.repo.transition(old, {'status':'PUBLISHED'}, {'status':'SUPERSEDED'})
            if target.status == 'CONFIRMED':
                revision = {'$or':[{'content_revision':0}, {'content_revision':{'$exists':False}}]} if target.content_revision == 0 else {'content_revision':target.content_revision}
                target = await self.repo.transition(target, {'status':'CONFIRMED', 'deleted_at':None,
                    **revision}, {'status':'PUBLISHED'})
            await self.repo.transition(job, {'workflow_token':job.workflow_token, 'active_version_id':job.active_version_id},
                {'active_version_id':target.id, 'results_taxonomy_version':target.taxonomy_version, 'pending_publication_id': None})
        await self.services.processor.rematch_job(job.id, target.id)
        return await self.repo.get(Job, job.id)

    async def submission(self, submission_id, extraction_id, result_id, expected_active_id, expected_status):
        processor = self.services.processor
        sub = await self.repo.get(ApplicationSubmission, submission_id)
        require(sub is not None, 'NOT_FOUND', 'Submission not found.', 404)
        app = await self.repo.get(Application, sub.application_id)
        require(app is not None and app.deleted_at is None, 'APPLICATION_UNAVAILABLE', 'Application unavailable.')
        async with job_guard(self.repo, app.job_id) as job:
            sub = await self.repo.get(ApplicationSubmission, submission_id)
            require(sub.processing_status == expected_status and sub.processing_status in ('PROCESSING','FAILED','PROCESSED'),
                'STATE_CONFLICT', 'Submission differs from the inspected state.')
            version = await self.repo.get(JobVersion, sub.job_version_id)
            require(version is not None and version.status == 'PUBLISHED' and job.active_version_id == sub.job_version_id and
                job.results_taxonomy_version in (None, version.taxonomy_version),
                'RECOVERY_CONTEXT_CHANGED', 'JD or taxonomy changed; inspect before choosing another recovery path.')
            extraction = await self.repo.get(CVExtraction, extraction_id)
            require(extraction is not None and extraction.candidate_id == app.candidate_id
                and extraction.document_id == sub.cv_document_id and extraction.taxonomy_version == version.taxonomy_version
                and sub.cv_extraction_id in (None, extraction.id), 'EXTRACTION_REFERENCE_CONFLICT', 'Exact extraction references differ.')
            config = await self.repo.active_scoring(job.id)
            require(sub.processing_config_snapshot is None or
                sub.processing_config_snapshot['role_weights'] == config.model_dump(mode='json')['role_weights'],
                'RECOVERY_CONTEXT_CHANGED', 'Role weights changed; this recovery cannot reuse the snapshot.')
            if result_id:
                result = await self.repo.get(MatchingResult, result_id)
                require(result is not None and result.application_id == app.id and result.submission_id == sub.id
                    and result.job_version_id == version.id and result.cv_extraction_id == extraction.id
                    and result.taxonomy_version == version.taxonomy_version,
                    'MATCHING_REFERENCE_CONFLICT', 'Exact result references differ.')
                exact_matching(result)
                require(exact_scoring(result).runtime_resolution_policy == RUNTIME_RESOLUTION_POLICY,
                    'SCORING_POLICY_UPGRADE_REQUIRED', 'Historical policy requires explicit rescore before recovery.')
                if not result.is_active:
                    result = await processor.matching.resume_staged_activation(result.id, expected_active_id=expected_active_id)
                else:
                    require(expected_active_id == str(result.id), 'STATE_CONFLICT', 'Exact active result acknowledgement required.')
            else:
                require(expected_active_id is None and not await self.repo.find(MatchingResult,
                    {'submission_id':sub.id, 'job_version_id':version.id}, limit=1),
                    'MATCHING_REFERENCE_CONFLICT', 'Existing results require an explicit result ID.')
                result = await processor.build_result(app, sub, version, extraction, config)
                result = await processor.matching.activate_new_matching_result(result, expected_active_id=None)
            await processor.scoring.reconcile(result, config)
            sub = await processor.point_to_extraction(sub, extraction)
            if sub.processing_status == 'PROCESSED':
                await processor.promote_locked(job, app, sub, config, recover_processed=True)
            else:
                if sub.processing_status == 'FAILED':
                    sub = await self.repo.transition(sub, {'processing_status':'FAILED'},
                        {'processing_status':'PROCESSING', 'processing_error':None})
                await processor.promote_locked(job, app, sub, config)
        return await self.repo.get(ApplicationSubmission, sub.id)

    async def reset_unwritten_submission(self, identifier, expected_status):
        sub = await self.repo.get(ApplicationSubmission, identifier)
        require(sub is not None and sub.processing_status == expected_status and expected_status == 'PROCESSING',
            'STATE_CONFLICT', 'An exact interrupted PROCESSING submission is required.')
        app = await self.repo.get(Application, sub.application_id)
        require(app is not None and app.deleted_at is None, 'APPLICATION_UNAVAILABLE', 'Application unavailable.')
        async with job_guard(self.repo, app.job_id):
            require(sub.cv_extraction_id is None and app.current_submission_id != sub.id
                and not await self.repo.find(CVExtraction, {'document_id':sub.cv_document_id}, limit=1)
                and not await self.repo.find(MatchingResult, {'submission_id':sub.id}, limit=1),
                'OFFLINE_RECOVERY_REQUIRED', 'Stored artifacts require exact-ID resume, not reset.')
            return await self.repo.transition(sub, {'processing_status':'PROCESSING', 'cv_extraction_id':None},
                {'processing_status':'SUBMITTED', 'processing_error':None,
                 'processing_config_version':None, 'processing_config_snapshot':None})

    async def reset_unwritten_jd(self, identifier, expected_status):
        version = await self.repo.get(JobVersion, identifier)
        require(version is not None and version.status == expected_status and expected_status == 'EXTRACTING',
            'STATE_CONFLICT', 'An exact interrupted EXTRACTING JD is required.')
        async with job_guard(self.repo, version.job_id):
            require(version.deleted_at is None and version.content_revision == 0 and version.confirmed_by is None
                and not version.mentions and not version.requirement_atoms and not version.requirement_clauses
                and version.requirement_tree is None and not version.review_items,
                'OFFLINE_RECOVERY_REQUIRED', 'Reviewed or partial JD cannot be reset.')
            return await self.repo.transition(version, {'status':'EXTRACTING', 'deleted_at':None}, {'status':'DRAFT'})

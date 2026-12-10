"""Safe online retries and startup dispatch. Partial writes require offline inspection."""
import asyncio
import logging

from app.core.exceptions import require
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import CVExtraction
from app.models.job import Job, JobVersion
from app.models.matching_result import MatchingResult
from app.models.document import StoredDocument
from app.services.workflow.access import authorize_job
from app.services.workflow.coordination import job_guard
from app.services.workflow.error_logging import log_background_failure


class ProcessingRecovery:
    def __init__(self, repository, processor, jobs):
        self.repo, self.processor, self.jobs = repository, processor, jobs
        self.tasks = set()

    async def retry_cv(self, actor, submission_id, expected_status):
        sub = await self.repo.get(ApplicationSubmission, submission_id)
        require(sub is not None, 'NOT_FOUND', 'Submission not found.', 404)
        app = await self.repo.get(Application, sub.application_id)
        require(app is not None and app.deleted_at is None, 'NOT_FOUND', 'Application not found.', 404)
        authorize_job(actor, await self.repo.get(Job, app.job_id))
        async with job_guard(self.repo, app.job_id):
            sub = await self.repo.get(ApplicationSubmission, submission_id)
            require(sub.processing_status == expected_status, 'STATE_CONFLICT', 'Submission changed; reload.')
            require(sub.processing_status in ('SUBMITTED', 'FAILED') and sub.cv_extraction_id is None
                and not sub.finalization_pending and app.current_submission_id != sub.id, 'OFFLINE_RECOVERY_REQUIRED', 'Partial processing requires offline inspection.')
            if hasattr(self.repo, 'processing_task_state'):
                require(await self.repo.processing_task_state(sub.id) not in ('PENDING', 'RUNNING'),
                    'STATE_CONFLICT', 'Submission is already queued or running; reload.')
            results = await self.repo.find(MatchingResult, {'submission_id': sub.id}, limit=1)
            extractions = await self.repo.find(CVExtraction, {'document_id': sub.cv_document_id}, limit=1)
            require(not results and not extractions, 'OFFLINE_RECOVERY_REQUIRED', 'Partial processing requires offline inspection.')
            document = await self.repo.get(StoredDocument, sub.cv_document_id)
            require(document is not None and document.document_type == 'CV', 'CV_UNAVAILABLE', 'CV source unavailable.')
            if sub.processing_status == 'FAILED':
                sub = await self.repo.transition(sub, {'processing_status': 'FAILED', 'cv_extraction_id': None},
                    {'processing_status': 'SUBMITTED', 'processing_error': None, 'processed_at': None,
                     'processing_config_version': None, 'processing_config_snapshot': None})
            return sub

    async def retry_jd(self, actor, job_id, number, expected_status):
        job, version = await self.jobs.version(actor, job_id, number)
        async with job_guard(self.repo, job.id):
            version = await self.repo.get(JobVersion, version.id)
            require(version.status == expected_status, 'STATE_CONFLICT', 'JD changed; reload.')
            require(version.status in ('DRAFT', 'EXTRACTION_FAILED') and version.content_revision == 0
                and not version.mentions and not version.requirement_atoms and not version.requirement_clauses
                and version.requirement_tree is None and not version.review_items and version.confirmed_by is None,
                'OFFLINE_RECOVERY_REQUIRED', 'Reviewed or partial JD requires offline inspection.')
            if version.status == 'EXTRACTION_FAILED':
                version = await self.repo.transition(version, {'status': 'EXTRACTION_FAILED',
                    '$or': [{'content_revision': 0}, {'content_revision': {'$exists': False}}]}, {'status': 'DRAFT'})
            return version

    async def dispatch(self, operation, identifier, stage):
        try:
            await operation(identifier)
        except Exception as exc:
            log_background_failure(logging.getLogger(__name__), exc, stage=stage, entity_id=identifier)

    async def start_pending(self, database):
        # Keyset scan: other workers claiming earlier rows cannot shift offsets.
        for model, state_field, state, operation, stage in (
                (ApplicationSubmission, 'processing_status', 'SUBMITTED', self.processor.process, 'STARTUP_CV'),
                (JobVersion, 'status', 'DRAFT', self.jobs.extract, 'STARTUP_JD')):
            after = None
            identifiers = []
            while True:
                query = {state_field: state}
                if model is JobVersion:
                    query['deleted_at'] = None
                if after is not None:
                    query['_id'] = {'$gt': after}
                rows = await database[model.Settings.name].find(query, {'_id': 1}).sort('_id', 1).limit(100).to_list(length=100)
                if not rows:
                    break
                identifiers.extend(row['_id'] for row in rows)
                after = rows[-1]['_id']
            async def batch(ids, operation=operation, stage=stage):
                for identifier in ids:
                    await self.dispatch(operation, identifier, stage)
            task = asyncio.create_task(batch(identifiers))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    async def stop(self):
        for task in list(self.tasks):
            task.cancel()
        if self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)

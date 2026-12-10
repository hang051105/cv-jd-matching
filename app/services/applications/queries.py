from app.core.exceptions import require
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import Candidate, CVExtraction
from app.models.document import StoredDocument
from app.models.job import Job, JobVersion
from app.repositories.base import object_id
from app.services.workflow.access import authorize_job, require_recruiter


class ApplicationQueries:
    def __init__(self, repository, matching_repository, storage, normalizations=None, runtime=None):
        self.repo, self.matching, self.storage = repository, matching_repository, storage
        self.normalizations = normalizations
        self.runtime = runtime

    async def set_recruitment_status(self, actor, application_id, status, *, automatic=False):
        from app.core.exceptions import WorkflowError
        app, _ = await self.application(actor, application_id)
        require(status in ('VIEWED', 'INTERVIEW', 'REJECTED'), 'INVALID_STATUS', 'Unsupported recruitment status.', 422)
        # Opening a profile never resets an interview/rejection decision.
        require(not automatic or status == 'VIEWED', 'INVALID_STATUS', 'Automatic action only marks a profile viewed.', 422)
        if automatic and app.recruitment_status != 'NEW':
            return {'recruitment_status': app.recruitment_status}
        expected = {'recruitment_status': app.recruitment_status, 'deleted_at': None}
        if app.recruitment_status == 'NEW':
            expected = {'$or': [{'recruitment_status': 'NEW'}, {'recruitment_status': {'$exists': False}}], 'deleted_at': None}
        try:
            app = await self.repo.transition(app, expected, {'recruitment_status': status})
        except WorkflowError as exc:
            if not automatic or exc.code != 'STATE_CONFLICT':
                raise
            app, _ = await self.application(actor, application_id)
        return {'recruitment_status': app.recruitment_status}

    async def application(self, actor, application_id):
        require_recruiter(actor)
        app = await self.repo.get(Application, application_id)
        require(app is not None and app.deleted_at is None, 'NOT_FOUND', 'Application not found.', 404)
        job = authorize_job(actor, await self.repo.get(Job, app.job_id))
        return app, job

    async def latest(self, app):
        rows = await ApplicationSubmission.find({'application_id': app.id}).sort('-version_number').limit(1).to_list()
        return rows[0] if rows else None

    async def history(self, actor, job_id, application_id, offset=0, limit=50):
        app, job = await self.application(actor, application_id)
        require(str(job.id) == str(job_id), 'NOT_FOUND', 'Application not found for this job.', 404)
        sub = await self.current(app)
        if job.active_version_id is None:
            return []
        rows = await self.matching.list_matching_history(sub.id, job.active_version_id, offset=offset, limit=limit)
        return [r.model_dump(mode='json') for r in rows]

    async def current(self, app):
        sub = await self.repo.get(ApplicationSubmission, app.current_submission_id) if app.current_submission_id else None
        require(sub is not None and sub.application_id == app.id and sub.processing_status == 'PROCESSED',
            'NO_CURRENT_SUBMISSION', 'No processed current submission.', 404)
        return sub

    async def result_is_current(self, job, result):
        if result is None or result.job_version_id != job.active_version_id:
            return False
        from app.core.exceptions import WorkflowError
        from app.services.ranking.context import RankingContext
        try:
            config = await self.repo.active_scoring(job.id)
            version = await self.repo.get(JobVersion, job.active_version_id)
        except WorkflowError:
            return False
        if version is None:
            return False
        target = RankingContext(job.active_version_id, config,
            job.results_taxonomy_version or version.taxonomy_version, version.extractor_version,
            getattr(self.runtime, 'language_version', None))
        return target.scores(result)[0] is not None

    async def listing(self, actor, *, offset=0, limit=50):
        require_recruiter(actor)
        # Scope and paginate the full application set in Mongo, without a job cap.
        rows = await Application.get_motor_collection().aggregate([
            {'$match': {'deleted_at': None}},
            {'$lookup': {'from': Job.Settings.name, 'localField': 'job_id', 'foreignField': '_id', 'as': 'job'}},
            {'$unwind': '$job'},
            {'$match': {'job.deleted_at': None, 'job.company_id': object_id(actor.company_id)}},
            # Filter incomplete initial applications before pagination, so an empty
            # row cannot shorten a page and hide later complete applications.
            {'$lookup': {'from': ApplicationSubmission.Settings.name, 'let': {'app_id': '$_id'},
                'pipeline': [{'$match': {'$expr': {'$eq': ['$application_id', '$$app_id']}}},
                    {'$limit': 1}, {'$project': {'_id': 1}}], 'as': '_submission'}},
            {'$match': {'_submission.0': {'$exists': True}}}, {'$unset': '_submission'},
            {'$sort': {'created_at': -1, '_id': -1}}, {'$skip': offset}, {'$limit': limit},
        ]).to_list(length=limit)
        by_job = {row['job']['_id']: Job.model_validate(row['job']) for row in rows}
        apps = [Application.model_validate({k: v for k, v in row.items() if k != 'job'}) for row in rows]
        output = []
        for app in apps:
            candidate = await self.repo.get(Candidate, app.candidate_id)
            if candidate is None or candidate.deleted_at is not None:
                continue
            latest = await self.latest(app)
            current = await self.repo.get(ApplicationSubmission, app.current_submission_id) if app.current_submission_id else None
            shown = current or latest
            if shown is None:
                continue  # an interrupted initial submission must not break the page
            require(shown.application_id == app.id, 'SUBMISSION_PROFILE_UNAVAILABLE', 'Application contact snapshot is unavailable.')
            profile = shown.submitted_profile
            job = by_job[app.job_id]
            result = None
            if current is not None and current.processing_status == 'PROCESSED' and job.active_version_id:
                result = await self.matching.get_active_matching_result(current.id, job.active_version_id)
            context_current = await self.result_is_current(job, result)
            ranking_ready = job.workflow_token is None and job.ranking_ready and context_current
            output.append({
                'application_id': str(app.id), 'candidate_id': str(candidate.id),
                'recruitment_status': app.recruitment_status,
                'candidate_name': profile.full_name, 'email': profile.email,
                'job_id': str(job.id), 'job_title': job.title,
                'current_submission_id': str(app.current_submission_id) if app.current_submission_id else None,
                'latest_submission': latest.model_dump(mode='json', exclude={'tracking_token_hash'}) if latest else None,
                'ranking_ready': ranking_ready,
                'rank': result.rank if ranking_ready else None, 'final_score': result.final_score if context_current else None,
            })
        for job in by_job.values():
            fresh = await self.repo.get(Job, job.id)
            if fresh.updated_at != job.updated_at or fresh.workflow_token is not None:
                for row in output:
                    if row['job_id'] == str(job.id):
                        row.update(rank=None, final_score=None, ranking_ready=False)
        return output

    async def cv(self, actor, application_id):
        app, _ = await self.application(actor, application_id)
        sub = await self.current(app) if app.current_submission_id else await self.latest(app)
        require(sub is not None, 'CV_NOT_FOUND', 'Original CV unavailable.', 404)
        doc = await self.repo.get(StoredDocument, sub.cv_document_id)
        require(doc is not None and doc.document_type == 'CV' and doc.storage_path is not None,
            'CV_NOT_FOUND', 'Original CV unavailable.', 404)
        return self.storage.resolve(doc.storage_path), ('CV-' + sub.receipt_code + '.pdf') if sub.receipt_code else doc.original_filename

    async def ranking(self, actor, job_id):
        from app.core.exceptions import WorkflowError
        from app.services.ranking.context import RankingContext
        from app.services.ranking.pool import project_pool
        from app.services.ranking import RankingService
        from app.services.jobs.review_validation import validate_positive_scoring_scope
        from app.services.processing.engine_pipeline import domain_config
        require_recruiter(actor)
        job = authorize_job(actor, await self.repo.get(Job, job_id))

        async def unavailable(status, message):
            _, _, pending, issues, counts = await project_pool(self.repo, self.matching, job, None)
            return dict(status=status, message=message, ranked=[], unranked=pending,
                latest_issues=issues, counts=counts)

        if job.workflow_token is not None:
            return await unavailable('UPDATING', 'Ranking is being updated.')
        if not job.ranking_ready or job.active_version_id is None or job.pending_publication_id is not None:
            return await unavailable('UNAVAILABLE', 'Ranking context is not available.')
        try:
            config = await self.repo.active_scoring(job.id)
            version = await self.repo.get(JobVersion, job.active_version_id)
            require(version is not None, 'ACTIVE_VERSION_UNAVAILABLE', 'Active JD is unavailable.')
            validate_positive_scoring_scope(version, domain_config(config), config.importance_overrides,
                allow_invalid_experience_scope=True, published_runtime=True)
        except WorkflowError:
            return await unavailable('UNAVAILABLE', 'Ranking context is not available.')
        target = RankingContext(job.active_version_id, config,
            job.results_taxonomy_version or version.taxonomy_version, version.extractor_version,
            getattr(self.runtime, 'language_version', None))
        entries, records, pending, issues, counts = await project_pool(self.repo, self.matching, job, target)
        try:
            expected = RankingService().rank(entries)
        except ValueError:
            return await unavailable('UNAVAILABLE', 'Ranking context is inconsistent.')
        output = []
        for ranked in expected:
            row, app, sub, metadata = records[ranked.matching_result_id]
            if row.rank != ranked.rank:
                return await unavailable('UNAVAILABLE', 'Ranking snapshot needs to be refreshed.')
            output.append(dict(metadata, rank=ranked.rank, final_score=ranked.final_score,
                email=sub.submitted_profile.email, receipt_code=sub.receipt_code,
                submitted_at=sub.submitted_at, recruitment_status=app.recruitment_status))
        fresh = await self.repo.get(Job, job.id)
        if fresh.workflow_token is not None or not fresh.ranking_ready or fresh.updated_at != job.updated_at:
            return await unavailable('UPDATING', 'Ranking changed during the read; refresh.')
        return dict(status='PARTIAL' if pending or issues else 'COMPLETE', ranked=output,
            unranked=pending, latest_issues=issues, counts=counts,
            context=dict(job_version_id=str(job.active_version_id), scoring_config_version=config.version,
                taxonomy_version=target.taxonomy_version))

    async def detail(self, actor, job_id, application_id):
        app, job = await self.application(actor, application_id)
        require(str(job.id) == str(job_id), 'NOT_FOUND', 'Application not found for this job.', 404)
        candidate = await self.repo.get(Candidate, app.candidate_id)
        require(candidate is not None and candidate.deleted_at is None, 'NOT_FOUND', 'Candidate not found.', 404)
        latest = await self.latest(app)
        if app.current_submission_id is None:
            latest_doc=await self.repo.get(StoredDocument,latest.cv_document_id) if latest else None
            require(latest is not None and latest.application_id == app.id, 'APPLICATION_INCOMPLETE', 'Initial submission was interrupted; submit the first CV again.')
            profile = latest.submitted_profile.model_dump(mode='json')
            diagnostics = ['NO_PROCESSED_CURRENT_SUBMISSION']
            if latest is not None:
                diagnostics.append(f'SUBMISSION_{latest.processing_status}')
                if latest.processing_error:
                    diagnostics.append(latest.processing_error.code)
            return {'recruitment_status': app.recruitment_status, 'candidate_profile': profile, 'latest_submission': latest.model_dump(mode='json', exclude={'tracking_token_hash'}) if latest else None,
                'current_submission': None, 'matching': None, 'diagnostics': diagnostics,
                'parser_warnings':latest_doc.warnings if latest_doc else []}
        sub = await self.current(app)
        profile = sub.submitted_profile.model_dump(mode='json')
        extraction = await self.repo.get(CVExtraction, sub.cv_extraction_id) if sub.cv_extraction_id else None
        require(extraction is not None and extraction.candidate_id == candidate.id and extraction.document_id == sub.cv_document_id,
            'EXTRACTION_REFERENCE_CONFLICT', 'Current extraction references are inconsistent.')
        result = await self.matching.get_active_matching_result(sub.id, job.active_version_id) if job.active_version_id else None
        if result:
            require(result.application_id == app.id and result.cv_extraction_id == extraction.id,
                'MATCHING_REFERENCE_CONFLICT', 'Current matching references are inconsistent.')
            if self.normalizations and result.cv_normalization_id:
                extraction, _ = await self.normalizations.get('CV', extraction, result.taxonomy_version)
        doc = await self.repo.get(StoredDocument, sub.cv_document_id)
        context_current = await self.result_is_current(job, result)
        fresh = await self.repo.get(Job, job.id)
        if fresh.updated_at != job.updated_at or fresh.workflow_token is not None:
            context_current = False
        matching_view = result.model_dump(mode='json') if context_current else None
        diagnostics = [] if context_current else ['CURRENT_MATCHING_NOT_READY']
        if job.workflow_token is not None or not job.ranking_ready:
            diagnostics.append('RANKING_NOT_READY')
            if matching_view is not None:
                matching_view['rank'] = None
        return {'recruitment_status': app.recruitment_status, 'candidate_profile': profile, 'submitted_profile': sub.submitted_profile.model_dump(mode='json'),
            'latest_submission': latest.model_dump(mode='json', exclude={'tracking_token_hash'}) if latest else None,
            'current_submission': sub.model_dump(mode='json', exclude={'tracking_token_hash'}), 'cv_extraction': extraction.model_dump(mode='json'),
            'matching': matching_view, 'parser_warnings': doc.warnings if doc else [], 'diagnostics': diagnostics}

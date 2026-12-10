"""Background orchestration only; existing Phase 3/6/8/9/10 algorithms are reused."""
import asyncio
import logging
from hashlib import sha256

from app.core.exceptions import WorkflowError, require
from app.models.application import Application, ApplicationSubmission
from app.models.base import utc_now
from app.models.candidate import CVExtraction
from app.models.document import StoredDocument
from app.models.job import Job, JobVersion
from app.models.matching_result import MatchingResult
from app.domain.document import ParsedDocument
from app.services.cv_extractor.structure import EXTRACTOR_VERSION as CV_EXTRACTOR_VERSION
from app.services.workflow.coordination import job_guard
from .engine_pipeline import cv_snapshot, legacy_scores, resolve_runtime_scores
from app.services.workflow.error_logging import log_background_failure


class ProcessingStageError(WorkflowError):
    def __init__(self, stage, error):
        self.stage = stage
        self.diagnostics = list(getattr(error, 'diagnostics', []))
        super().__init__(getattr(error, 'code', 'PROCESSING_FAILED'), 'Submission processing could not be completed.')


async def at_stage(stage, operation):
    from .progress import stage_started
    stage_started(stage)
    from time import perf_counter
    started=perf_counter()
    try:
        return await operation
    except Exception as exc:
        raise ProcessingStageError(stage, exc) from exc
    finally:
        logging.getLogger(__name__).info('processing_stage stage=%s duration_ms=%.1f',stage,(perf_counter()-started)*1000)


class ApplicationProcessor:
    def __init__(self, repository, matching, runtime, pipeline, scoring, storage, proposals=None, normalizations=None):
        self.repo, self.matching, self.runtime = repository, matching, runtime
        self.pipeline, self.scoring, self.storage = pipeline, scoring, storage
        self.proposals = proposals
        self.normalizations = normalizations

    async def claim(self, sub, job_id):
        async with job_guard(self.repo, job_id, wait_timeout=None):
            # Another dispatch may finish/claim this submission while we wait.
            current = await self.repo.get(ApplicationSubmission, sub.id)
            if current is None or current.processing_status != 'SUBMITTED':
                return None
            require(current.cv_extraction_id is None
                and not await self.repo.find(CVExtraction, {'document_id': current.cv_document_id}, limit=1)
                and not await self.repo.find(MatchingResult, {'submission_id': current.id}, limit=1),
                'OFFLINE_RECOVERY_REQUIRED', 'Submitted work has stored artifacts; inspect exact IDs before recovery.')
            config = await self.repo.active_scoring(job_id)
            current = await self.repo.transition(current, {'processing_status': 'SUBMITTED'}, {
                'processing_status': 'PROCESSING', 'processing_config_version': config.version,
                'processing_config_snapshot': config.model_dump(mode='json')})
            return current, config

    async def build_result(self, app, sub, version, extraction, config, taxonomy_version=None):
        jd_normalization_id = cv_normalization_id = None
        if self.normalizations:
            taxonomy_version = taxonomy_version or version.taxonomy_version
            version, jd_normalization_id = await self.normalizations.get('JD', version, taxonomy_version)
            extraction, cv_normalization_id = await self.normalizations.get('CV', extraction, taxonomy_version)
        require(extraction.taxonomy_version == version.taxonomy_version, 'TAXONOMY_VERSION_CONFLICT',
            'CV and JD must use the same taxonomy snapshot.')
        cv = cv_snapshot(extraction)
        matching = await at_stage('MATCHING', self.pipeline.match(version, cv, config, utc_now().date()))
        from app.services.jobs.job_version_service import compatible_overrides
        scores = await at_stage('SCORING', self.pipeline.score(matching, version, config, importance_overrides=compatible_overrides(version, config)))
        scores = resolve_runtime_scores(scores)
        explanation = await at_stage('EXPLANATION', self.pipeline.explain(matching, scores, version, cv))
        jd_doc = await self.repo.get(StoredDocument, version.source_document_id)
        cv_doc = await self.repo.get(StoredDocument, sub.cv_document_id)
        require(jd_doc is not None and cv_doc is not None and jd_doc.canonical_text is not None and cv_doc.canonical_text is not None,
            'CANONICAL_TEXT_UNAVAILABLE', 'Canonical source text unavailable.')
        require(bool(matching.language_conversion_version), 'LANGUAGE_VERSION_UNAVAILABLE', 'Matching language version unavailable.')
        return MatchingResult(application_id=app.id, submission_id=sub.id, job_version_id=version.id,
            cv_extraction_id=extraction.id, requirement_matches=matching.requirement_matches,
            **legacy_scores(scores).model_dump(), **explanation.persistence_texts(),
            taxonomy_version=matching.taxonomy_version, language_conversion_version=matching.language_conversion_version,
            jd_extractor_version=matching.jd_extractor_version, cv_extractor_version=matching.cv_extractor_version,
            matcher_version=matching.matcher_version, active_scoring_config_version=config.version,
            jd_text_hash=sha256(jd_doc.canonical_text.encode('utf-8')).hexdigest(),
            cv_text_hash=sha256(cv_doc.canonical_text.encode('utf-8')).hexdigest(),
            matching_snapshot=matching.model_dump(mode='json'), scoring_snapshot=scores.model_dump(mode='json'),
            explanation_snapshot=explanation.model_dump(mode='json'),
            jd_normalization_id=jd_normalization_id, cv_normalization_id=cv_normalization_id)

    async def recompute_taxonomy(self, actor, job_id, taxonomy_version=None):
        from app.services.workflow.access import authorize_job
        authorize_job(actor, await self.repo.get(Job, job_id))
        require(self.normalizations is not None, 'NORMALIZATION_UNAVAILABLE', 'Normalization service unavailable.', 503)
        target = taxonomy_version or await self.runtime.default_taxonomy_version()
        await self.runtime.taxonomy(target)
        from app.services.matching.models import MATCHER_VERSION
        from app.services.scoring.models import SCORER_VERSION
        async with job_guard(self.repo, job_id) as job:
            version = await self.repo.get(JobVersion, job.active_version_id) if job.active_version_id else None
            require(version is not None and version.status == 'PUBLISHED', 'NO_PUBLISHED_VERSION', 'Publish a JD first.')
            config = await self.repo.active_scoring(job.id)
            await self.repo.transition(job, {'workflow_token': job.workflow_token}, {'ranking_ready': False})
            for app, sub in await self.repo.current_submissions(job.id):
                try:
                    existing = await self.matching.get_active_matching_result(sub.id, version.id)
                    extraction = await self.repo.get(CVExtraction, sub.cv_extraction_id)
                    require(extraction is not None, 'CV_EXTRACTION_UNAVAILABLE', 'Stored CV extraction unavailable.')
                    from app.services.ranking.context import RankingContext
                    context = RankingContext(version.id, config, target, version.extractor_version,
                        getattr(self.runtime, 'language_version', None))
                    compatible, _ = context.scores(existing)
                    if compatible is not None and extraction.extractor_version == CV_EXTRACTOR_VERSION:
                        if app.result_error:
                            await self.repo.transition(app, {'current_submission_id': sub.id}, {'result_error': None})
                        continue
                    # Algorithm upgrades require a new extraction; taxonomy-only
                    # changes derive a new immutable normalization snapshot.
                    if extraction.extractor_version != CV_EXTRACTOR_VERSION:
                        pinned = version.model_copy(update={'taxonomy_version': extraction.taxonomy_version})
                        extraction = await self.compatible_extraction(app, sub, pinned, extraction)
                        await self.point_to_extraction(sub, extraction)
                    result = await self.build_result(app, sub, version, extraction, config, target)
                    await self.matching.activate_new_matching_result(result, expected_active_id=existing.id if existing else None)
                    if app.result_error:
                        await self.repo.transition(app, {'current_submission_id': sub.id}, {'result_error': None})
                except Exception as exc:
                    log_background_failure(logging.getLogger(__name__), exc, stage='TAXONOMY_UPDATE',
                        job_id=job.id, application_id=app.id, submission_id=sub.id)
                    await self.repo.transition(app, {'current_submission_id': sub.id}, {'result_error': {
                        'stage': 'TAXONOMY_UPDATE', 'code': getattr(exc, 'code', 'RESULT_UPDATE_FAILED'),
                        'message': 'The current result could not be updated; recovery may be required.'}})
            job = await self.repo.transition(job, {'workflow_token': job.workflow_token}, {'results_taxonomy_version': target})
            await self.scoring.rerank_locked(job, config)
        return {'job_version_id': str(version.id), 'version_number': version.version_number,
                'taxonomy_version': target, 'status': 'UPDATED'}

    async def taxonomy_status(self, actor, job_id):
        from app.services.workflow.access import authorize_job
        job = authorize_job(actor, await self.repo.get(Job, job_id))
        version = await self.repo.get(JobVersion, job.active_version_id) if job.active_version_id else None
        latest = await self.runtime.default_taxonomy_version()
        current = job.results_taxonomy_version or (version.taxonomy_version if version else None)
        return {'current_taxonomy_version': current, 'latest_taxonomy_version': latest,
                'stale': current is not None and current != latest}

    async def compatible_extraction(self, app, sub, version, extraction):
        require(extraction is not None and extraction.document_id == sub.cv_document_id
            and extraction.candidate_id == app.candidate_id, 'CV_EXTRACTION_UNAVAILABLE', 'CV extraction source mismatch.')
        if extraction.taxonomy_version == version.taxonomy_version and extraction.extractor_version == CV_EXTRACTOR_VERSION:
            return extraction
        if self.normalizations and extraction.extractor_version == CV_EXTRACTOR_VERSION:
            return extraction  # taxonomy-only changes derive a cached normalization below
        document = await self.repo.get(StoredDocument, sub.cv_document_id)
        require(document is not None and document.document_type == 'CV'
            and bool(document.canonical_text and document.canonical_text.strip()) and document.parsing_method is not None,
            'CANONICAL_TEXT_UNAVAILABLE', 'Cannot re-extract CV without its canonical source.')
        parsed = ParsedDocument(raw_text=document.raw_text, canonical_text=document.canonical_text,
            blocks=document.blocks, sections=document.sections, parsing_method=document.parsing_method,
            warnings=document.warnings)
        extractor = await self.runtime.cv_extractor(version.taxonomy_version)
        cv = await at_stage('REEXTRACT_CV', asyncio.to_thread(extractor.extract, parsed, document_id=str(document.id)))
        require(cv.taxonomy_version == version.taxonomy_version and cv.document_id == str(document.id)
            and cv.extractor_version == CV_EXTRACTOR_VERSION,
            'TAXONOMY_VERSION_CONFLICT', 'Re-extractor returned an incompatible snapshot.')
        extraction = await self.repo.insert(CVExtraction(**(cv.model_dump() | {
            'document_id': document.id, 'candidate_id': app.candidate_id})))
        if self.proposals:
            await self.proposals.collect_cv(extraction, parsed)
        return extraction

    async def point_to_extraction(self, sub, extraction):
        if sub.cv_extraction_id != extraction.id:
            sub = await self.repo.transition(sub, {'cv_extraction_id': sub.cv_extraction_id},
                {'cv_extraction_id': extraction.id})
        return sub

    async def process(self, submission_id):
        sub = await self.repo.get(ApplicationSubmission, submission_id)
        if sub is None or sub.processing_status != 'SUBMITTED':
            return
        app = await self.repo.get(Application, sub.application_id)
        stage = 'CLAIM'
        claimed = False
        try:
            require(app is not None and app.deleted_at is None, 'APPLICATION_UNAVAILABLE', 'Application unavailable.')
            claim = await self.claim(sub, app.job_id)
            if claim is None:
                return
            sub, config = claim
            claimed = True
            stage = 'PARSE_CV'
            version = await self.repo.get(JobVersion, sub.job_version_id)
            require(version is not None and version.job_id == app.job_id, 'PINNED_VERSION_UNAVAILABLE', 'Pinned JD version unavailable.')
            document = await self.repo.get(StoredDocument, sub.cv_document_id)
            require(document is not None and document.document_type == 'CV', 'CV_UNAVAILABLE', 'CV source unavailable.')
            content = await asyncio.to_thread(self.storage.read, document.storage_path)
            parsed = await at_stage('PARSE_CV',asyncio.to_thread(self.runtime.parser.parse_file, content,
                document_type='CV', original_filename=document.original_filename))
            require(parsed.file_hash == document.file_hash, 'DOCUMENT_HASH_CONFLICT', 'Original CV bytes changed.')
            document = await self.repo.save_parsed(document, parsed.stored_document_fields(storage_path=document.storage_path))
            from app.services.document_parser.quality import assess_reading
            quality=assess_reading(parsed)
            if quality.status=='INSUFFICIENT':
                await self.repo.transition(sub,{'processing_status':'PROCESSING','cv_extraction_id':None},{
                    'processing_status':'NEEDS_RESUBMISSION','processing_error':{
                        'stage':'READING_QUALITY','code':'CV_UNREADABLE',
                        'message':'Chưa đọc đủ nội dung CV để đánh giá. Vui lòng nộp lại PDF có chữ rõ hoặc bản scan rõ nét bằng mã nộp lại CV.',
                        'diagnostics':list(quality.reasons)}})
                return
            stage = 'EXTRACT_CV'
            extractor = await self.runtime.cv_extractor(version.taxonomy_version)
            cv = await at_stage('EXTRACT_CV',asyncio.to_thread(extractor.extract, parsed.document, document_id=str(document.id)))
            extraction = await self.repo.insert(CVExtraction(**(cv.model_dump() | {
                'document_id': document.id, 'candidate_id': app.candidate_id})))
            if self.proposals:
                await self.proposals.collect_cv(extraction, parsed.document)
            sub = await self.repo.transition(sub, {'processing_status': 'PROCESSING', 'cv_extraction_id': None},
                {'cv_extraction_id': extraction.id})
            stage = 'MATCH_SCORE_EXPLAIN'
            result = await self.build_result(app, sub, version, extraction, config)
            stage = 'PERSISTENCE'
            result = await self.matching.activate_new_matching_result(result, expected_active_id=None)
            stage = 'FINALIZE'
            async with job_guard(self.repo, app.job_id, wait_timeout=None) as job:
                active = await self.repo.active_scoring(job.id)
                if job.active_version_id == version.id:
                    result = await self.scoring.reconcile(result, active)
                # A newer published JD is a genuine rematch, separate from the
                # pinned initial result. Preserve both and reuse CV extraction.
                if job.active_version_id != version.id:
                    target = await self.repo.get(JobVersion, job.active_version_id)
                    require(target is not None and target.status == 'PUBLISHED', 'ACTIVE_VERSION_UNAVAILABLE', 'Active JD unavailable.')
                    extraction = await self.compatible_extraction(app, sub, target, extraction)
                    rematch = await self.build_result(app, sub, target, extraction, active)
                    await self.matching.activate_new_matching_result(rematch, expected_active_id=None)
                    sub = await self.point_to_extraction(sub, extraction)
                elif self.normalizations and job.results_taxonomy_version and job.results_taxonomy_version != version.taxonomy_version:
                    current_result = await self.matching.get_active_matching_result(sub.id, version.id)
                    rematch = await self.build_result(app, sub, version, extraction, active, job.results_taxonomy_version)
                    await self.matching.activate_new_matching_result(rematch, expected_active_id=current_result.id if current_result else None)
                await self.promote_locked(job, app, sub, active)
        except Exception as exc:
            stage = getattr(exc, 'stage', stage)
            if not claimed and isinstance(exc, WorkflowError) and exc.code in ('WORKFLOW_BUSY', 'STATE_CONFLICT'):
                # A queued attempt is still safe to dispatch later; do not turn contention into failure.
                return
            if not claimed:
                # A competing processor owns PROCESSING; never fail its attempt.
                current = await self.repo.get(ApplicationSubmission, submission_id)
                if current is not None and current.processing_status != 'SUBMITTED':
                    return
            log_background_failure(logging.getLogger(__name__), exc, stage=stage,
                job_id=app.job_id if app else None, application_id=sub.application_id,
                submission_id=submission_id, document_id=sub.cv_document_id)
            current = await self.repo.get(ApplicationSubmission, submission_id)
            if current is not None and current.processing_status in ('SUBMITTED', 'PROCESSING'):
                await self.repo.transition(current, {'processing_status': current.processing_status}, {
                    'processing_status': 'FAILED', 'processing_error': {'stage': stage,
                    'code': exc.code if isinstance(exc, WorkflowError) else 'PROCESSING_FAILED',
                    'message': 'Submission processing could not be completed.',
                    'diagnostics': list(getattr(exc, 'diagnostics', []))}})
            if app is not None and stage in ('MATCHING', 'SCORING', 'EXPLANATION',
                    'MATCH_SCORE_EXPLAIN', 'PERSISTENCE', 'FINALIZE'):
                try:
                    async with job_guard(self.repo, app.job_id, wait_timeout=None) as job:
                        active = await self.repo.active_scoring(job.id)
                        await self.scoring.rerank_locked(job, active)
                except WorkflowError as blocking_error:
                    if blocking_error.code != 'STATE_CONFLICT':
                        raise
                    # The active writer also checks failed submissions before ranking.

    async def promote_locked(self, job, app, sub, config, *, recover_processed=False):
        app = await self.repo.get(Application, app.id)
        require(app is not None and app.deleted_at is None, 'APPLICATION_UNAVAILABLE', 'Application unavailable.')
        old_id = app.current_submission_id
        old = await self.repo.get(ApplicationSubmission, old_id) if old_id else None
        require(old is None or (old.application_id == app.id and old.processing_status == 'PROCESSED'),
            'INVALID_CURRENT_SUBMISSION', 'Current submission is inconsistent.')
        if sub.processing_status == 'PROCESSED':
            require(recover_processed, 'STATE_CONFLICT', 'Processed promotion requires explicit recovery.')
            processed = sub
        else:
            processed = await self.repo.transition(sub, {'processing_status': 'PROCESSING'},
                {'processing_status': 'PROCESSED', 'processed_at': utc_now(), 'finalization_pending': True})
        if old is not None and old.id != sub.id and old.version_number >= sub.version_number:
            await self.repo.transition(processed, {'processing_status': 'PROCESSED'}, {'finalization_pending': False})
            return  # a late older completion never replaces a newer success
        promoted = False
        cleared_error = False
        try:
            await self.repo.transition(job, {'workflow_token': job.workflow_token}, {'ranking_ready': False})
            if old_id != sub.id:
                await self.repo.transition(app, {'current_submission_id': old_id, 'deleted_at': None},
                    {'current_submission_id': sub.id, 'result_error': None})
                promoted = True
            elif app.result_error:
                await self.repo.transition(app, {'current_submission_id': sub.id}, {'result_error': None})
                cleared_error = True
            await self.scoring.rerank_locked(job, config)
            await self.repo.transition(processed, {'processing_status': 'PROCESSED'}, {'finalization_pending': False})
        except Exception:
            if promoted:
                await self.repo.transition(app, {'current_submission_id': sub.id},
                    {'current_submission_id': old_id, 'result_error': app.result_error})
            elif cleared_error:
                await self.repo.transition(app, {'current_submission_id': sub.id}, {'result_error': app.result_error})
            if old_id != sub.id:
                await self.repo.transition(processed, {'processing_status': 'PROCESSED'}, {
                    'processing_status': 'FAILED', 'finalization_pending': False,
                    'processing_error': {'stage': 'FINALIZE', 'code': 'FINALIZATION_FAILED',
                        'message': 'Current promotion could not be completed.'}})
                await self.scoring.rerank_locked(job, config)
            raise

    async def rematch_job(self, job_id, version_id):
        app = sub = None
        try:
            async with job_guard(self.repo, job_id, wait_timeout=None) as job:
                require(job.active_version_id == version_id, 'VERSION_CONFLICT', 'Published version changed.')
                version = await self.repo.get(JobVersion, version_id)
                require(version is not None and version.status == 'PUBLISHED' and version.job_id == job.id,
                    'ACTIVE_VERSION_UNAVAILABLE', 'Active published JD is unavailable.')
                require(job.pending_publication_id is None, 'PUBLICATION_RECOVERY_REQUIRED',
                    'An exact pending publication must be recovered first.')
                config = await self.repo.active_scoring(job_id)
                if job.active_scoring_config_id:
                    from .config_activation import repair_flags
                    config = await repair_flags(self.repo, job, config)
                target_taxonomy = job.results_taxonomy_version or version.taxonomy_version
                await self.repo.transition(job, {'workflow_token': job.workflow_token}, {'ranking_ready': False})
                for app, sub in await self.repo.current_submissions(job_id):
                    try:
                        existing = await self.matching.get_active_matching_result(sub.id, version_id)
                        if existing is not None:
                            extraction = await self.repo.get(CVExtraction, existing.cv_extraction_id)
                            require(existing.taxonomy_version == target_taxonomy
                                and extraction is not None and (extraction.taxonomy_version == target_taxonomy or bool(existing.cv_normalization_id))
                                and extraction.document_id == sub.cv_document_id and extraction.candidate_id == app.candidate_id,
                                'TAXONOMY_VERSION_CONFLICT', 'Existing matching result has incompatible CV extraction.')
                            from app.services.ranking.context import RankingContext
                            context = RankingContext(version.id, config, target_taxonomy, version.extractor_version,
                                getattr(self.runtime, 'language_version', None))
                            compatible, _ = context.scores(existing)
                            if compatible is not None:
                                await self.point_to_extraction(sub, extraction)
                                if app.result_error:
                                    await self.repo.transition(app, {'current_submission_id': sub.id}, {'result_error': None})
                                continue  # exact current runtime context; no relabelling
                        extraction = await self.repo.get(CVExtraction, sub.cv_extraction_id)
                        require(extraction is not None, 'CV_EXTRACTION_UNAVAILABLE', 'Stored CV extraction unavailable.')
                        extraction = await self.compatible_extraction(app, sub, version, extraction)
                        result = await self.build_result(app, sub, version, extraction, config, target_taxonomy)
                        await self.matching.activate_new_matching_result(result, expected_active_id=existing.id if existing else None)
                        await self.point_to_extraction(sub, extraction)
                        if app.result_error:
                            await self.repo.transition(app, {'current_submission_id': sub.id}, {'result_error': None})
                    except Exception as exc:
                        log_background_failure(logging.getLogger(__name__), exc,
                            stage=getattr(exc, 'stage', 'REMATCH'), job_id=job_id, version_id=version_id,
                            application_id=app.id, submission_id=sub.id)
                        await self.repo.transition(app, {'current_submission_id': sub.id}, {'result_error': {
                            'stage': 'REMATCH', 'code': exc.code if isinstance(exc, WorkflowError) else 'REMATCH_FAILED',
                            'message': 'The current result could not be updated; recovery may be required.'}})
                await self.scoring.rerank_locked(job, config)
        except Exception as exc:
            log_background_failure(logging.getLogger(__name__), exc, stage=getattr(exc, 'stage', 'REMATCH'),
                job_id=job_id, version_id=version_id, application_id=app.id if app else None,
                submission_id=sub.id if sub else None, document_id=sub.cv_document_id if sub else None)

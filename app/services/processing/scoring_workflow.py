"""Rescore exact stored matches and rank exact scores; never call a matcher."""
from app.core.exceptions import require
from app.models.job import Job, JobVersion
from app.models.candidate import CVExtraction
from app.models.application import Application, ApplicationSubmission
from app.models.scoring_config import ScoringConfig
from app.services.ranking.models import RankingEntry
from app.services.workflow.access import authorize_job
from app.services.workflow.coordination import job_guard
from .engine_pipeline import cv_snapshot, domain_config, legacy_scores, resolve_runtime_scores
from .snapshots import exact_matching, exact_scoring, previous_score
from app.services.jobs.review_validation import validate_positive_scoring_scope
from .engine_pipeline import RUNTIME_RESOLUTION_POLICY, canonical_importance


class ScoringWorkflow:
    def __init__(self, repository, matching, pipeline, ranker, normalizations=None):
        self.repo, self.matching, self.pipeline, self.ranker = repository, matching, pipeline, ranker
        self.normalizations = normalizations

    async def get(self, actor, job_id):
        job = authorize_job(actor, await self.repo.get(Job, job_id))
        require(job.workflow_token is None, 'STATE_CONFLICT', 'Job is being updated.')
        return await self.repo.active_scoring(job.id)

    async def calculate(self, result, config):
        version = await self.repo.get(JobVersion, result.job_version_id)
        extraction = await self.repo.get(CVExtraction, result.cv_extraction_id)
        require(version is not None and extraction is not None, 'RESULT_SOURCE_UNAVAILABLE', 'Result sources unavailable.')
        if self.normalizations and result.jd_normalization_id:
            version, _ = await self.normalizations.get('JD', version, result.taxonomy_version)
            extraction, _ = await self.normalizations.get('CV', extraction, result.taxonomy_version)
        validate_positive_scoring_scope(version, domain_config(config), config.importance_overrides,
            allow_invalid_experience_scope=True, published_runtime=True)
        matching = exact_matching(result)
        from app.services.matching.models import MATCHER_VERSION
        from app.services.cv_extractor.structure import EXTRACTOR_VERSION
        require(matching.matcher_version == MATCHER_VERSION and matching.cv_extractor_version == EXTRACTOR_VERSION,
            'MATCHING_POLICY_UPGRADE_REQUIRED', 'Rematch/re-extract historical implementations before rescoring.')
        scores = await self.pipeline.score(matching, version, config, importance_overrides=config.importance_overrides)
        scores = resolve_runtime_scores(scores)
        require(scores.final_score is not None, 'SCORING_INCOMPLETE',
            'Technical scoring failure; active configuration was not changed.')
        explanation = await self.pipeline.explain(matching, scores, version, cv_snapshot(extraction))
        return scores, explanation

    async def persist_score(self, result, scores, explanation):
        history = result.scoring_history + [previous_score(result)]
        return await self.repo.transition(result, {'is_active': True, 'updated_at': result.updated_at,
            'active_scoring_config_version': result.active_scoring_config_version},
            legacy_scores(scores).model_dump() | explanation.persistence_texts() | {
                'active_scoring_config_version': int(scores.active_scoring_config_version), 'rank': None,
                'scoring_snapshot': scores.model_dump(mode='json'),
                'explanation_snapshot': explanation.model_dump(mode='json'), 'scoring_history': history})

    async def reconcile(self, result, config):
        if result.active_scoring_config_version == config.version:
            scores = exact_scoring(result)
            require(scores.scoring_config == domain_config(config) and scores.importance_overrides == canonical_importance(exact_matching(result),config.importance_overrides),
                'SCORING_STATE_CONFLICT', 'Version and exact scoring configuration disagree.')
            return result
        scores, explanation = await self.calculate(result, config)
        return await self.persist_score(result, scores, explanation)

    async def has_scoring_failure(self, job):
        offset = 0
        while True:
            failed = await self.repo.find(ApplicationSubmission, {
                'job_version_id': job.active_version_id, 'processing_status': 'FAILED'},
                limit=100, offset=offset)
            for sub in failed:
                if not sub.processing_error or sub.processing_error.stage not in (
                        'MATCHING', 'SCORING', 'EXPLANATION', 'MATCH_SCORE_EXPLAIN', 'PERSISTENCE', 'FINALIZE'):
                    continue
                app = await self.repo.get(Application, sub.application_id)
                if app is None or app.deleted_at is not None or app.job_id != job.id:
                    continue
                current = await self.repo.get(ApplicationSubmission, app.current_submission_id) if app.current_submission_id else None
                if current is None or current.version_number < sub.version_number:
                    return True
            if len(failed) < 100:
                return False
            offset += 100

    async def block_ranking_locked(self, job, rows):
        require(job.workflow_token is not None, 'WRITER_GUARD_REQUIRED', 'Ranking requires a job writer guard.')
        for row in rows:
            if row.rank is not None:
                await self.repo.transition(row, {'is_active': True, 'updated_at': row.updated_at}, {'rank': None})
        await self.repo.transition(job, {'workflow_token': job.workflow_token}, {
            'ranking_ready': False, 'workflow_error': {'stage': 'SCORING', 'code': 'SCORING_INCOMPLETE',
            'message': 'Technical scoring failure blocks this job ranking.'}})

    async def rerank_locked(self, job, config):
        """Caller holds job guard; rank reads remain unavailable until completion."""
        fresh = await self.repo.get(Job, job.id)
        require(fresh.workflow_token is not None, 'WRITER_GUARD_REQUIRED', 'Ranking requires a job writer guard.')
        require(fresh.pending_publication_id is None, 'PUBLICATION_RECOVERY_REQUIRED',
            'An exact pending publication must be recovered before ranking.')
        await self.repo.transition(fresh, {'workflow_token': fresh.workflow_token}, {'ranking_ready': False})
        active = await self.repo.active_scoring(job.id)
        require(active.id == config.id, 'SCORING_STATE_CONFLICT', 'Active config changed before ranking.')
        version = await self.repo.get(JobVersion, job.active_version_id)
        require(version is not None, 'ACTIVE_VERSION_UNAVAILABLE', 'Active JD is unavailable.')
        validate_positive_scoring_scope(version, domain_config(config), config.importance_overrides,
            allow_invalid_experience_scope=True, published_runtime=True)
        rows = await self.matching.get_active_matching_results_for_job(job.id, job.company_id)
        from app.services.ranking.context import RankingContext
        from app.services.ranking.pool import project_pool
        target = RankingContext(fresh.active_version_id, config,
            fresh.results_taxonomy_version or version.taxonomy_version, version.extractor_version,
            getattr(getattr(self.pipeline, 'runtime', None), 'language_version', None))
        entries, records, _, _, _ = await project_pool(self.repo, self.matching, job, target)
        # Candidate-specific failures are excluded by the projection. The pure
        # ranker still validates scope/tie consistency for every included row.
        included_ids = set(records)
        for row in rows:
            if str(row.id) not in included_ids and row.rank is not None:
                await self.repo.transition(row, {'is_active': True, 'updated_at': row.updated_at}, {'rank': None})
        ranked = self.ranker.rank(entries)
        by_id = {key: value[0] for key, value in records.items()}
        for entry in ranked:
            row = by_id[entry.matching_result_id]
            await self.repo.transition(row, {'is_active': True, 'updated_at': row.updated_at,
                'active_scoring_config_version': config.version}, {'rank': entry.rank})
        active = await self.repo.active_scoring(job.id)
        require(active.id == config.id, 'SCORING_STATE_CONFLICT', 'Active config changed during ranking.')
        await self.repo.transition(fresh, {'workflow_token': fresh.workflow_token,
            'active_version_id': fresh.active_version_id}, {'ranking_ready': True, 'workflow_error': None})
        return ranked

    async def update(self, actor, job_id, *, config=None, importance=None):
        authorize_job(actor, await self.repo.get(Job, job_id))
        async with job_guard(self.repo, job_id) as job:
            require(job.pending_publication_id is None, 'PUBLICATION_RECOVERY_REQUIRED',
                'Recover the exact pending publication before changing scoring.')
            old = await self.repo.active_scoring(job.id)
            require(config is None or config.role_weights == old.role_weights,
                'ROLE_WEIGHTS_CHANGE_UNSUPPORTED', 'Role weights cannot be changed through rescore.', 422)
            overrides = dict(old.importance_overrides)
            if importance is not None:
                version = await self.repo.get(JobVersion, job.active_version_id) if job.active_version_id else None
                require(version is not None, 'NO_PUBLISHED_VERSION', 'Publish requirements before editing importance.')
                clause_ids = {clause.id for clause in version.requirement_clauses}
                require(set(importance) <= clause_ids, 'UNKNOWN_REQUIREMENT', 'Importance keys must reference published clauses.', 422)
                # The supplied map replaces this config field; omitted clauses
                # use their immutable JD importance. {} explicitly clears overrides.
                overrides = dict(importance)
            proposed = ScoringConfig(**(config or domain_config(old)).model_dump(), job_id=job.id,
                version=await self.repo.next_scoring_version(job.id), created_by=actor.id,
                importance_overrides=overrides, is_active=False)
            require(sum(proposed.importance_weights.model_dump().values()) > 0,
                'ZERO_IMPORTANCE_DENOMINATOR', 'Scoring needs a positive importance weight.', 422)
            version = await self.repo.get(JobVersion, job.active_version_id) if job.active_version_id else None
            if version is not None:
                validate_positive_scoring_scope(version, domain_config(proposed), overrides)
            rows = await self.matching.get_active_matching_results_for_job(job.id, job.company_id)
            # Legacy/missing snapshots or unresolved scores fail before activation.
            calculated = [(row, *(await self.calculate(row, proposed))) for row in rows]
            proposed = await self.repo.insert(proposed)
            await self.repo.transition(job, {'workflow_token': job.workflow_token}, {'ranking_ready': False})
            from .config_activation import activate_config
            proposed = await activate_config(self.repo, job, old, proposed)
            for row, scores, explanation in calculated:
                await self.persist_score(row, scores, explanation)
            await self.rerank_locked(job, proposed)
            return proposed

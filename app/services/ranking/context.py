"""Explicit runtime target, never inferred from a surviving candidate."""
from dataclasses import dataclass
from app.services.cv_extractor.structure import EXTRACTOR_VERSION as CV_VERSION
from app.services.matching.models import MATCHER_VERSION
from app.services.scoring.models import SCORER_VERSION
from app.services.processing.engine_pipeline import domain_config, RUNTIME_RESOLUTION_POLICY, canonical_importance
from app.services.processing.snapshots import exact_matching, exact_scoring
from app.core.exceptions import WorkflowError


@dataclass(frozen=True)
class RankingContext:
    job_version_id: object
    config: object
    taxonomy_version: str
    jd_extractor_version: str
    language_conversion_version: str | None

    def scores(self, result):
        if result is None:
            return None, 'RESULT_NOT_READY'
        if result.job_version_id != self.job_version_id:
            return None, 'INCOMPATIBLE'
        # Model defaults describe newly created drafts; they are not evidence
        # that an older persisted result ran this implementation.
        if not result.scoring_snapshot or any(key not in result.scoring_snapshot for key in
                ('scorer_version', 'runtime_resolution_policy', 'cv_extractor_version', 'matcher_version')):
            return None, 'RECOVERY_REQUIRED'
        try:
            matching = exact_matching(result)
            scores = exact_scoring(result)
        except (WorkflowError, ValueError):
            return None, 'RECOVERY_REQUIRED'
        expected = dict(active_scoring_config_version=str(self.config.version),
            scoring_config=domain_config(self.config), importance_overrides=canonical_importance(matching,self.config.importance_overrides),
            taxonomy_version=self.taxonomy_version, jd_extractor_version=self.jd_extractor_version,
            cv_extractor_version=CV_VERSION, matcher_version=MATCHER_VERSION, scorer_version=SCORER_VERSION,
            runtime_resolution_policy=RUNTIME_RESOLUTION_POLICY,
            language_conversion_version=self.language_conversion_version)
        if any(getattr(scores, key) != value for key, value in expected.items()):
            return None, 'INCOMPATIBLE'
        if scores.final_score is None:
            return None, 'RESULT_NOT_READY'
        if result.final_score != float(scores.final_score):
            return None, 'RECOVERY_REQUIRED'
        return scores, None


def evidence_lower_bound(scores):
    def contains(unit):
        return bool(unit.inputs.get('evidence_lower_bound')) or any(contains(c) for c in unit.children)
    return any(contains(unit) for unit in scores.requirement_scores)

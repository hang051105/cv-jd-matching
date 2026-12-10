"""Lossless JSON persistence, with Decimal serialized as strings by Pydantic."""
from app.core.exceptions import require
from app.domain.scoring import ScoreBreakdown
from app.models.matching_result import ScoringSnapshot
from app.services.matching.models import MatchingDraft
from app.services.scoring.models import ScoringDraft


def exact_matching(result):
    require(result.matching_snapshot is not None, 'EXACT_MATCHING_SNAPSHOT_REQUIRED',
        'Legacy result has no exact matching snapshot; use an explicit rematch workflow.')
    snapshot = MatchingDraft.model_validate(result.matching_snapshot)
    require(all(getattr(snapshot, key) == getattr(result, key) for key in (
        'taxonomy_version', 'matcher_version', 'jd_extractor_version', 'cv_extractor_version', 'language_conversion_version'))
        and snapshot.requirement_matches == result.requirement_matches,
        'MATCHING_SNAPSHOT_CONFLICT', 'Exact matching snapshot disagrees with persisted provenance.')
    return snapshot


def exact_scoring(result):
    require(result.scoring_snapshot is not None, 'EXACT_SCORING_SNAPSHOT_REQUIRED',
        'Legacy display scores cannot reconstruct exact ranking inputs.')
    snapshot = ScoringDraft.model_validate(result.scoring_snapshot)
    require(snapshot.active_scoring_config_version == str(result.active_scoring_config_version)
        and all(getattr(snapshot, key) == getattr(result, key) for key in (
            'taxonomy_version', 'matcher_version', 'jd_extractor_version', 'cv_extractor_version', 'language_conversion_version')),
        'SCORING_SNAPSHOT_CONFLICT', 'Exact scoring snapshot disagrees with persisted provenance.')
    return snapshot


def previous_score(result):
    scores = exact_scoring(result)
    return ScoringSnapshot(scoring_config_version=result.active_scoring_config_version,
        scores=ScoreBreakdown(**{key: getattr(result, key) for key in ScoreBreakdown.model_fields}),
        rank=result.rank, strengths=result.strengths, gaps=result.gaps,
        scoring_snapshot=scores.model_dump(mode='json'), explanation_snapshot=result.explanation_snapshot,
        scorer_version=scores.scorer_version)

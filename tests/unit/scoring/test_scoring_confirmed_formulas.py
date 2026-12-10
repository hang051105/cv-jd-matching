from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.requirement import Requiredness, RequirementImportance
from app.domain.scoring import ScoringConfig, ScoreBreakdown
from app.services.scoring import ScoringEngine
from .conftest import atomic, bundle, score, temporal


@pytest.mark.parametrize('assertion,authority,expected', [
    ('USED', 'EXACT', '1'), ('STATED', 'EXACT', '.85'),
    ('LEARNING', 'EXACT', '.4'), ('USED', 'GROUP', '.75'),
    ('STATED', 'GROUP', '.6375'),
])
def test_official_skill_products(assertion, authority, expected):
    result = score(atomic(assertion=assertion, authority=authority, status='PARTIAL' if authority == 'GROUP' or assertion == 'LEARNING' else 'SATISFIED'))
    assert result.requirement_scores[0].score == Decimal(expected)
    assert result.final_score == result.required_score == Decimal(expected) * 100


def test_all_of_parent_once_and_parent_importance_not_child_weight():
    draft, jd = bundle(atomic('python'), atomic('fastapi', category='technical', authority='GROUP', status='PARTIAL'), expression='ALL_OF')
    config = ScoringConfig(concept_weights={'group_specific': .8})
    result = ScoringEngine().score(draft, config, config_version='config-2', jd_metadata=jd, importance_overrides={'c': 'HIGH'})
    parent = result.requirement_scores[0]
    assert parent.score == Decimal('.9')
    assert parent.inputs['child_weights'] == [1, 1]
    assert parent.importance_weight == 3
    assert all(child.importance_weight is None for child in parent.children)
    assert result.required_score == result.final_score == 90


def test_required_preferred_are_independent_of_category_weight():
    draft, jd = bundle(atomic('a', assertion='STATED'),
        atomic('b', category='experience', temporal=temporal(18, required=3)),
        atomic('c', category='certification', assertion='PREPARING', status='PARTIAL'))
    # Change the frozen fixture's third clause to PREFERRED before scoring.
    for clauses in (draft.requirement_clauses, jd.requirement_clauses):
        clauses[2].requiredness = Requiredness.PREFERRED
        clauses[2].importance = RequirementImportance.LOW
    before = draft.model_dump()
    engine = ScoringEngine()
    first = engine.score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    config = ScoringConfig(category_weights={'technical': .2, 'experience': .6, 'education': 0,
        'soft_skill': 0, 'language': 0, 'certification': .2})
    second = engine.score(draft, config, config_version='config-2', jd_metadata=jd)
    assert first.required_score == second.required_score == Decimal('67.5')
    assert first.preferred_score == second.preferred_score == 60
    assert second.final_score == 59
    assert first.final_score != second.final_score
    assert draft.model_dump() == before


def test_no_required_is_na_and_preferred_still_drives_final():
    draft, jd = bundle(atomic(category='certification', assertion='PREPARING', status='PARTIAL'), requiredness='PREFERRED')
    result = ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    assert result.required_score is None
    assert result.preferred_score == result.final_score == 60


@pytest.mark.parametrize('config', [ScoringConfig(), ScoringConfig(category_weights={
    'technical': .13, 'experience': .17, 'education': .19, 'soft_skill': .23, 'language': .11, 'certification': .17})])
def test_all_categories_full_and_subset_full_stay_bounded(config):
    items = [atomic('tech'), atomic('exp', category='experience', temporal=temporal(54)),
        atomic('edu', category='education'), atomic('soft', category='soft_skill'),
        atomic('lang', category='language', comparisons=[{'method': 'SAME_TEST'}]),
        atomic('cert', category='certification', assertion='OBTAINED')]
    for subset in (items, items[:3], items[1:4], items[:1]):
        result = score(*subset, config=config)
        assert result.final_score == 100
        assert result.required_score == 100


def test_zero_scores_and_unresolved_positive_weight():
    result = score(atomic(primary=False, status='MISSING'))
    assert result.final_score == result.required_score == 0
    unresolved = score(atomic(category='experience', temporal=temporal(None)))
    assert unresolved.final_score is None and unresolved.required_score is None


def test_repeating_active_weights_do_not_round_full_score_early():
    config = ScoringConfig(category_weights={'technical': .01, 'experience': .01, 'education': .01,
        'soft_skill': .97, 'language': 0, 'certification': 0})
    result = score(atomic('tech'), atomic('exp', category='experience', temporal=temporal(54)),
        atomic('edu', category='education'), config=config)
    assert result.final_score == 100


def test_unknown_zero_weight_category_does_not_penalize_final_or_fake_summary():
    config = ScoringConfig(category_weights={'technical': 1, 'experience': 0, 'education': 0,
        'soft_skill': 0, 'language': 0, 'certification': 0})
    result = score(atomic('tech'), atomic('exp', category='experience', temporal=temporal(None)), config=config)
    assert result.final_score == 100
    assert result.required_score is None  # Summary has no category weights.


@pytest.mark.parametrize('value', [None, 0, 70, 100])
def test_domain_summary_metric_scale_and_null(value):
    scores = ScoreBreakdown(required_score=value, preferred_score=value, final_score=50)
    assert ScoreBreakdown.model_validate_json(scores.model_dump_json()) == scores


@pytest.mark.parametrize('value', [-1, 100.1, float('nan'), float('inf')])
def test_domain_invalid_summary_metric(value):
    with pytest.raises(ValidationError):
        ScoreBreakdown(required_score=value, preferred_score=value, final_score=50)

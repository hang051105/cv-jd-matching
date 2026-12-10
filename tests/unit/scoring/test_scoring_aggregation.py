from decimal import Decimal
import pytest

from app.domain.scoring import ScoringConfig
from app.services.scoring import ScoringEngine
from app.services.scoring.category_scorer import aggregate_categories
from app.services.scoring.models import RequirementScoreDraft
from .conftest import atomic, bundle, score


def test_any_of_uses_children_despite_unknown_parent_and_no_bonus():
    config = ScoringConfig(certification_weights={'related_preparing': .4, 'related_obtained': .85})
    result = score(atomic('a', category='certification', authority='GROUP', assertion='PREPARING', status='PARTIAL'),
        atomic('b', category='certification', authority='GROUP', assertion='OBTAINED', status='UNKNOWN'),
        atomic('c', category='certification', assertion='PREPARING', status='PARTIAL'), expression='ANY_OF', config=config)
    assert len(result.requirement_scores) == 1
    parent = result.requirement_scores[0]
    assert [child.score for child in parent.children] == [Decimal('.4'), Decimal('.85'), Decimal('.6')]
    assert parent.score == Decimal('.85')
    assert next(c for c in result.category_scores if c.category == 'certification').score == Decimal('.85')
    duplicate = score(atomic('a', category='certification', assertion='OBTAINED'),
        atomic('b', category='certification', assertion='OBTAINED'), expression='ANY_OF')
    assert duplicate.requirement_scores[0].score == 1


def test_all_of_uses_official_equal_child_weights():
    result = score(atomic('a', category='certification', assertion='OBTAINED'),
        atomic('b', category='certification', assertion='PREPARING', status='PARTIAL'), expression='ALL_OF')
    parent = result.requirement_scores[0]
    assert parent.score == Decimal('.8')
    assert [child.score for child in parent.children] == [1, Decimal('.6')]
    assert parent.inputs['child_weights'] == [1, 1]
    assert next(c for c in result.category_scores if c.category == 'certification').score == Decimal('.8')
    assert result.required_score == result.final_score == 80


def test_ambiguous_not_scored():
    draft, jd = bundle(atomic(), expression='AMBIGUOUS')
    # Phase 8 retains the original expression but does not match ambiguous children.
    draft.requirement_matches[0].children = []
    draft.audit.pop('clause:c/0')
    result = ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    assert result.requirement_scores[0].score is None


def test_preferred_and_importance_rescore():
    draft, jd = bundle(atomic('a', category='certification', assertion='OBTAINED'),
        atomic('b', category='certification', assertion='PREPARING', status='PARTIAL'))
    engine = ScoringEngine()
    first = engine.score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd,
        importance_overrides={'c-a': 'HIGH', 'c-b': 'LOW'})
    assert next(c for c in first.category_scores if c.category == 'certification').score == Decimal('.9')
    custom = engine.score(draft, ScoringConfig(importance_weights={'high': 1, 'low': 3}), config_version='config-2', jd_metadata=jd,
        importance_overrides={'c-a': 'HIGH', 'c-b': 'LOW'})
    assert next(c for c in custom.category_scores if c.category == 'certification').score == Decimal('.7')
    assert custom.active_scoring_config_version == 'config-2'


@pytest.mark.parametrize('requiredness,weight', [('REQUIRED', 2), ('PREFERRED', 1)])
def test_default_importance_no_hard_rejection(requiredness, weight):
    draft, jd = bundle(atomic(category='certification', status='MISSING', primary=False), requiredness=requiredness)
    result = ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    assert result.requirement_scores[0].score == 0
    assert result.requirement_scores[0].importance_weight == weight
    assert 'rejected' not in type(result).model_fields


@pytest.mark.parametrize('active', [
    ['technical', 'experience', 'education', 'soft_skill', 'language', 'certification'],
    ['technical', 'experience', 'education', 'soft_skill', 'language'],
    ['technical', 'experience', 'education', 'soft_skill'], ['technical'],
])
def test_dynamic_category_weights(active):
    units = [RequirementScoreDraft(requirement_id=key, path=key, category=key, score=Decimal('.5'),
        importance_weight=Decimal(2), education_component='degree' if key == 'education' else None) for key in active]
    categories = aggregate_categories(units, ScoringConfig())
    assert sum(c.effective_weight for c in categories) == pytest.approx(Decimal(1))
    for category in categories:
        assert category.active == (category.category in active)
        assert category.score == (Decimal('.5') if category.active else None)
        if not category.active:
            assert category.effective_weight == 0


def test_configured_zero_weight_and_zero_denominator():
    config = ScoringConfig(category_weights={'technical': 1, 'experience': 0, 'education': 0,
        'soft_skill': 0, 'language': 0, 'certification': 0})
    units = [RequirementScoreDraft(requirement_id=key, path=key, category=key, score=1, importance_weight=1)
        for key in ('technical', 'experience')]
    categories = aggregate_categories(units, config)
    assert next(c for c in categories if c.category == 'experience').effective_weight == 0
    empty_denominator = aggregate_categories(units[1:], config)
    assert next(c for c in empty_denominator if c.active).effective_weight is None


def test_final_required_full_and_absent_preferred_is_na():
    result = score(atomic(category='certification', assertion='OBTAINED'))
    assert result.required_score == result.final_score == 100
    assert result.preferred_score is None
    assert not result.diagnostics

def test_degree_and_major_in_one_clause_are_aggregated_separately():
    from app.services.processing.engine_pipeline import resolve_runtime_scores
    result = resolve_runtime_scores(score(
        atomic('degree', category='education', entity_type='DEGREE'),
        atomic('major', category='education', entity_type='MAJOR', status='MISSING', primary=False),
        expression='ALL_OF'))
    education = next(c for c in result.category_scores if c.category == 'education')
    assert education.active
    assert education.score == Decimal('.4')
    assert result.final_score == 40

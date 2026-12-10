from decimal import Decimal, localcontext
import pytest

from app.domain.scoring import ScoringConfig
from .conftest import atomic, temporal, score


@pytest.mark.parametrize('months,comparator,required,upper,expected', [
    (24, 'GTE', 3, None, 'ratio'), (24, 'GT', 2, None, '.95'),
    (18, 'GT', 2, None, '.75'), (25, 'GT', 2, None, '1'),
    (36, 'BETWEEN', 1, 2, '0'), (54, 'GTE', 3, None, '1'),
    (12, 'GTE', 3, None, 'third'), (42, 'GT', 2, None, '1'),
    (0, 'GTE', 3, None, '0'),
])
def test_confirmed_temporal_and_pilot_durations_consumed(months, comparator, required, upper, expected):
    result = score(atomic(category='experience', temporal=temporal(months, comparator, required, upper))).requirement_scores[0]
    with localcontext() as context:
        context.prec = 34
        target = Decimal(2) / 3 if expected == 'ratio' else Decimal(1) / 3 if expected == 'third' else Decimal(expected)
    assert result.score == target
    assert Decimal(result.inputs['relevant_duration']) == months


def test_partial_duration_uses_known_subtotal():
    result = score(atomic(category='experience', temporal=temporal(30, complete=False))).requirement_scores[0]
    with localcontext() as context:
        context.prec = 34
        assert result.score == Decimal(30) / 36
    assert result.inputs['temporal_complete'] is False


def test_custom_strict_gt_boundary():
    result = score(atomic(category='experience', temporal=temporal(24, 'GT', 2)),
        config=ScoringConfig(special_rules={'strict_gt_boundary_score': .9})).requirement_scores[0]
    assert result.score == Decimal('.9')


def test_role_weight_change_is_not_silently_applied_to_old_duration():
    result = score(atomic(category='experience', temporal=temporal(24)),
        config=ScoringConfig(role_weights={'related': .4})).requirement_scores[0]
    assert result.score is None
    assert 'ROLE_WEIGHTS_CHANGED_REQUIRES_LIFECYCLE_POLICY' in result.diagnostics


@pytest.mark.parametrize('comparator', ['EQ'])
def test_unfrozen_experience_comparator_formula(comparator):
    result = score(atomic(category='experience', temporal=temporal(24, comparator))).requirement_scores[0]
    assert result.score is None


def test_no_duration_recomputed_from_segments():
    # The scorer consumes the published total; it is not a second temporal engine.
    frozen = temporal(54)
    assert not frozen.segments
    result = score(atomic(category='experience', temporal=frozen)).requirement_scores[0]
    assert result.score == 1

from decimal import Decimal

import pytest

from app.services.ranking import RankingService
from app.services.scoring.models import RequirementScoreDraft
from tests.unit.ranking.test_ranking_order_rules import entry


@pytest.mark.parametrize('field,value', [
    ('requirement_id', 'other'), ('importance_weight', Decimal(2)),
    ('education_component', 'major'), ('requiredness', 'PREFERRED'),
])
def test_same_categories_cannot_hide_different_requirement_scope(field, value):
    first, second = entry('a'), entry('b')
    unit = RequirementScoreDraft(requirement_id='criterion', path='root',
        category='technical', requiredness='REQUIRED', importance_weight=1, score=1)
    first.scores.requirement_scores = [unit]
    second.scores.requirement_scores = [unit.model_copy(deep=True, update={field: value})]
    with pytest.raises(ValueError, match='Mixed requirement scope'):
        RankingService().rank([first, second])


def test_zero_weight_required_pool_is_inactive_not_unresolved():
    value = entry('a', required=None)
    value.scores.requirement_scores = [RequirementScoreDraft(requirement_id='zero', path='root',
        category='technical', requiredness='REQUIRED', importance_weight=0, score=0)]
    assert RankingService().rank([value])[0].rank == 1

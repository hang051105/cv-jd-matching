from decimal import Decimal
import pytest
from app.domain.scoring import ScoringConfig
from .conftest import atomic, score, temporal


@pytest.mark.parametrize('kind', ['ANY_OF', 'OPEN_ANY_OF'])
@pytest.mark.parametrize('cert,years,winner', [
    ('1', '.8', 'cert'), ('.7', '.9', 'exp'), ('1', '1', 'exp')])
def test_cross_category_choice_scores_once_in_winning_group(kind, cert, years, winner):
    config = ScoringConfig(certification_weights={'exact_obtained': float(cert)})
    result = score(atomic('cert', category='certification', assertion='OBTAINED'),
        atomic('exp', category='experience', temporal=temporal(Decimal(years)*24, required=2)),
        config=config, expression=kind)
    unit = result.requirement_scores[0]
    assert unit.inputs['winning_child'] == winner
    assert unit.score == max(Decimal(cert), Decimal(years))
    assert unit.category == {'cert': 'certification', 'exp': 'experience'}[winner]
    assert [c.category for c in result.category_scores if c.active] == [unit.category]
    assert result.final_score == 100 * unit.score


def test_weight_cannot_override_better_child_score():
    config = ScoringConfig(evidence_weights={'stated_technical': .8})
    unit = score(atomic('tech', assertion='STATED'),
        atomic('cert', category='certification', assertion='OBTAINED'),
        config=config, expression='ANY_OF').requirement_scores[0]
    assert unit.category == 'certification' and unit.inputs['winning_child'] == 'cert'


def test_equal_score_uses_weight_then_original_order():
    items = (atomic('cert', category='certification', assertion='OBTAINED'), atomic('tech'))
    assert score(*items, expression='ANY_OF').requirement_scores[0].category == 'technical'
    config = ScoringConfig(category_weights={'technical': .1, 'certification': .1,
        'experience': .3, 'education': .2, 'soft_skill': .2, 'language': .1})
    unit = score(*items, config=config, expression='ANY_OF').requirement_scores[0]
    assert unit.category == 'certification' and unit.inputs['winning_child'] == 'cert'


def test_unknown_alternative_is_not_silently_scored_or_given_an_owner():
    unit = score(atomic('cert', category='certification', assertion='OBTAINED'),
        atomic('tech', authority='UNRESOLVED', status='UNKNOWN'), expression='ANY_OF').requirement_scores[0]
    assert unit.score is None and unit.category is None
    assert 'winning_child' not in unit.inputs


def test_same_category_or_preserves_max_and_negation():
    unit = score(atomic('python', assertion='NEGATED', status='MISSING'),
        atomic('java', assertion='STATED'), expression='ANY_OF').requirement_scores[0]
    assert unit.score == Decimal('.85') and unit.inputs['winning_child'] == 'java'


def test_cross_category_winners_can_differ_inside_one_ranking():
    from app.services.processing.engine_pipeline import resolve_runtime_scores
    from app.services.ranking import RankingEntry, RankingService

    candidates = [
        (atomic('tech'), atomic('cert', category='certification', primary=False, status='MISSING')),
        (atomic('tech', status='UNKNOWN', assertion='UNKNOWN'),
         atomic('cert', category='certification', assertion='OBTAINED')),
    ]
    entries = []
    for index, atoms in enumerate(candidates):
        scores = resolve_runtime_scores(score(*atoms, expression='ANY_OF'))
        assert scores.requirement_scores[0].category == ('technical', 'certification')[index]
        assert scores.final_score == 100
        key = str(index)
        entries.append(RankingEntry(matching_result_id=key, application_id=key, submission_id=key,
            candidate_id=key, job_version_id='jd', scores=scores))
    assert [result.rank for result in RankingService().rank(entries)] == [1, 1]

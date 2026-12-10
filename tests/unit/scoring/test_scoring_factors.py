from decimal import Decimal
import pytest

from app.domain.scoring import ScoringConfig
from .conftest import atomic, score


@pytest.mark.parametrize('assertion,expected', [('USED', '1'), ('STATED', '.85'), ('LEARNING', '.4'), ('ASPIRATIONAL', '.4')])
def test_technical_evidence_times_exact_concept(assertion, expected):
    result = score(atomic(assertion=assertion, status='PARTIAL' if assertion in ('LEARNING', 'ASPIRATIONAL') else 'SATISFIED')).requirement_scores[0]
    assert result.evidence_factor == Decimal(expected)
    assert result.score == Decimal(expected)
    assert not result.diagnostics


@pytest.mark.parametrize('assertion', ['USED', 'STATED'])
def test_soft_evidence_is_full(assertion):
    result = score(atomic(category='soft_skill', assertion=assertion)).requirement_scores[0]
    assert result.evidence_factor == 1


@pytest.mark.parametrize('authority,expected', [('EXACT', '1'), ('ALIAS', '1'), ('GROUP', '.75')])
def test_concept_factors(authority, expected):
    result = score(atomic(authority=authority, status='PARTIAL' if authority == 'GROUP' else 'SATISFIED')).requirement_scores[0]
    assert result.concept_factor == Decimal(expected)


def test_semantic_specific_is_cap_not_invented_similarity_formula():
    result = score(atomic(authority='SEMANTIC', status='PARTIAL')).requirement_scores[0]
    assert result.concept_factor_cap == Decimal('.25')
    assert result.concept_factor is None and result.score is None


@pytest.mark.parametrize('authority,expected', [('GROUP', '1'), ('SEMANTIC', '.25')])
def test_open_any_equivalent_factors(authority, expected):
    result = score(atomic(authority=authority), expression='OPEN_ANY_OF').requirement_scores[0].children[0]
    assert result.concept_factor == Decimal(expected)


def test_learning_equivalent_relation_missing_metadata_not_guessed():
    result = score(atomic(authority='GROUP', assertion='LEARNING', status='PARTIAL'), expression='OPEN_ANY_OF').requirement_scores[0].children[0]
    assert result.evidence_factor == Decimal('.4')
    assert result.concept_factor is None
    assert 'EQUIVALENCE_METADATA_MISSING' in result.diagnostics


def test_negated_primary_has_no_positive_score():
    result = score(atomic(assertion='NEGATED', status='MISSING')).requirement_scores[0]
    assert result.score == 0 and result.evidence_factor == 0


def test_used_primary_not_cancelled_by_supporting_negated():
    item = atomic()
    item[0].candidate_mention_ids.append('negative')
    item[1].assertions['negative'] = 'NEGATED'
    item[1].authorities['negative'] = 'EXACT'
    assert score(item).requirement_scores[0].evidence_factor == 1


def test_untrustworthy_used_is_not_positive():
    result = score(atomic(assertion='USED', status='UNKNOWN')).requirement_scores[0]
    assert result.score is None and result.evidence_factor is None


def test_custom_factors():
    config = ScoringConfig(evidence_weights={'stated_technical': .7, 'stated_soft_skill': .9}, concept_weights={'group_specific': .5})
    result = score(atomic(assertion='STATED', authority='GROUP', status='PARTIAL'), config=config).requirement_scores[0]
    assert result.evidence_factor == Decimal('.7') and result.concept_factor == Decimal('.5')
    assert result.score == Decimal('.35')
    soft = score(atomic(category='soft_skill', assertion='STATED'), config=config).requirement_scores[0]
    assert soft.evidence_factor == Decimal('.9')


def test_pilot_fe02_and_be02_factors():
    # Frozen matching decisions, not a fabricated extraction from pilot PDFs.
    result = score(atomic('react', assertion='LEARNING', status='PARTIAL'),
        atomic('angular', assertion='NEGATED', status='MISSING'), atomic('java', primary=False, status='MISSING'),
        atomic('fastapi-project', assertion='USED'))
    values = {r.requirement_id: r for r in result.requirement_scores}
    assert values['react'].evidence_factor == Decimal('.4')
    assert values['angular'].score == values['java'].score == 0
    assert values['fastapi-project'].evidence_factor == 1

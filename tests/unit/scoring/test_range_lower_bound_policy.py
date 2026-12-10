"""User decision 13/11/2026: a source range 'X–Y years' requires at least X; Y is not a cap."""
from decimal import Decimal

import pytest

from app.domain.evidence import Evidence
from app.domain.requirement import ExperienceConstraint, NumericConstraint, RequirementAtom
from app.services.processing.engine_pipeline import range_as_minimum
from .conftest import atomic, temporal, score


def _atom(**kw):
    ev = Evidence(document_id='jd', text='3–5 years', start=0, end=9)
    return RequirementAtom(id='atom-range', category=kw.pop('category', 'experience'), evidence=[ev], **kw)


def test_experience_range_becomes_minimum_and_source_atom_is_unchanged():
    source = _atom(experience_constraint=ExperienceConstraint(
        duration=NumericConstraint(comparator='BETWEEN', value=3, upper_value=5, unit='years')))
    projected = range_as_minimum(source)
    assert projected.experience_constraint.duration.comparator.value == 'GTE'
    assert projected.experience_constraint.duration.value == 3
    assert projected.experience_constraint.duration.upper_value is None
    assert source.experience_constraint.duration.comparator.value == 'BETWEEN'


def test_skill_duration_range_becomes_minimum():
    source = _atom(category='technical', skill_duration=NumericConstraint(
        comparator='BETWEEN', value=6, upper_value=12, unit='months'))
    assert range_as_minimum(source).skill_duration.comparator.value == 'GTE'


@pytest.mark.parametrize('comparator', ['LT', 'LTE', 'GTE'])
def test_explicit_maximum_and_minimum_are_unchanged(comparator):
    source = _atom(experience_constraint=ExperienceConstraint(
        duration=NumericConstraint(comparator=comparator, value=2, unit='years')))
    assert range_as_minimum(source) is source


@pytest.mark.parametrize('months,expected', [(66, 1), (36, 1), (18, Decimal('.5'))])
def test_projected_range_scores_like_a_minimum(months, expected):
    # 3–5 years projected to >= 3 years: 66 months is no longer zero.
    r = score(atomic(category='experience', temporal=temporal(months, 'GTE', 3, None))).requirement_scores[0]
    assert r.score == expected
    assert 'EXPERIENCE_UPPER_BOUND_EXCEEDED' not in r.diagnostics


def test_published_runtime_does_not_block_on_unconfirmed_custom_target(monkeypatch):
    # The publish gate stays strict; matching an already published version does not.
    from app.core.exceptions import WorkflowError
    from app.services.jobs import review_validation as rv
    monkeypatch.setattr(rv, 'unscorable_target', lambda value, atom, targets: 'CUSTOM_REVIEW_REQUIRED')
    from tests.unit.matching.conftest import mention, jd_of
    jd = jd_of(mention('Python', 'TECHNICAL_SKILL'))
    import pytest as _pytest
    with _pytest.raises(WorkflowError):
        rv.validate_scoring_requirements(jd)
    assert rv.validate_scoring_requirements(jd, published_runtime=True)


@pytest.mark.parametrize('entity_type', ['DEGREE', 'MAJOR'])
def test_studying_unknown_year_scores_configured_forty_percent(entity_type):
    r = score(atomic(category='education', entity_type=entity_type, status='PARTIAL', authority='EXACT',
                     assertion='STUDYING', warnings=('EDUCATION_STUDYING_UNKNOWN_YEAR_V1',))).requirement_scores[0]
    assert r.score == Decimal('0.4')


def test_education_partial_without_the_studying_policy_stays_unresolved():
    r = score(atomic(category='education', entity_type='MAJOR', status='PARTIAL', authority='GROUP',
                     assertion='OBTAINED')).requirement_scores[0]
    assert r.score is None and 'EDUCATION_SCORING_UNRESOLVED' in r.diagnostics

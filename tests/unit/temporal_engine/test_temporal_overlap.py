# P-TIME: fixed MONTH ends are inclusive; YEAR uses conservative lower bounds.
from decimal import Decimal

import pytest

from app.domain.scoring import ScoringConfig, RoleWeights
from .conftest import make_cv


@pytest.mark.parametrize('intervals,months', [
    ([('2022-01', '2023-01'), ('2024-01', '2025-01')], 26),
    ([('2023-01', '2025-01'), ('2024-07', '2025-07')], 31),
    ([('2023-01', '2025-01'), ('2023-07', '2024-07')], 25),
    ([('2023-01', '2025-01'), ('2023-01', '2025-01')], 25),
    ([('2023-01', '2024-01'), ('2024-01', '2025-01')], 25),
    ([('2023-01', '2024-01'), ('2023-07', '2024-07'), ('2024-01', '2025-01')], 25),
    ([('2022-01', '2024-01'), ('2024-02', '2026-08')], 56),
])
def test_union_shapes(calculate, intervals, months):
    result = calculate(make_cv(*(dict(start=a, end=b) for a, b in intervals)))
    assert result.complete and result.relevant_months == months
    assert sum(s.weighted_months for s in result.segments) == months
    assert all(a.end <= b.start for a, b in zip(result.segments, result.segments[1:]))


@pytest.mark.parametrize('kind,factor', [('FULL_TIME', 1), ('PART_TIME', 1), ('FREELANCE', 1), ('CONTRACT', 1), ('INTERNSHIP', 0)])
def test_employment_contributions(calculate, kind, factor):
    result = calculate(make_cv(dict(type=kind, start='2026-01', end='2026-07')))
    assert result.employments[0].interval.raw_months == 7
    assert result.employments[0].employment_contribution == factor
    assert result.relevant_months == 7 * factor


def test_unknown_employment_type_keeps_duration(calculate):
    result = calculate(make_cv(dict(type='UNKNOWN')))
    fact = result.employments[0]
    assert fact.interval.raw_months == 25 and fact.employment_contribution is None
    assert fact.weighted_months is None and result.relevant_months is None
    assert not result.complete


def test_unknown_freelance_with_known_union(calculate):
    result = calculate(make_cv(dict(), dict(type='FREELANCE', start=None, end=None)))
    assert result.known_months == 25 and result.relevant_months is None
    assert result.employments[1].interval.raw_months is None
    assert not result.complete


def test_max_weight_per_segment(calculate):
    result = calculate(make_cv(dict(role='Backend', start='2023-01', end='2025-01'),
        dict(role='Frontend', start='2024-01', end='2026-01')), role='Backend')
    # ROLE_CREDIT_TIERS_V1 (user decision 20/11/2026): same group 0.25, related 0.5, narrower 0.7, semantic 0.25.
    assert result.relevant_months == Decimal('28.00')
    assert [s.contribution for s in result.segments] == [1, 1, Decimal('0.25')]
    assert result.segments[1].winning_employment_ids == ['job-0']


def test_internship_cannot_inflate_overlap(calculate):
    result = calculate(make_cv(dict(start='2023-01', end='2025-01'),
        dict(type='INTERNSHIP', start='2022-01', end='2026-01')))
    assert result.relevant_months == 25
    assert all(s.employment_ids == ['job-0'] for s in result.segments)


def test_configured_zero_weight_is_known_exclusion(calculate):
    result = calculate(make_cv(dict()), config=ScoringConfig(role_weights=RoleWeights(exact=0)))
    assert result.complete and result.relevant_months == 0


def test_days_overlap_uses_exact_days(calculate):
    result = calculate(make_cv(dict(start='2024-02-28', end='2024-03-02'), dict(start='2024-03-01', end='2024-03-04')))
    assert result.relevant_days == 5 and result.relevant_months == 0


def test_year_intervals_union_without_fabricated_months(calculate):
    result = calculate(make_cv(dict(start='2022', end='2024'), dict(start='2023', end='2025')))
    assert result.relevant_months == 36  # YEAR_RANGE_DIFFERENCE_V1 (16/11/2026)
    assert all(f.start_date.month is None and f.start_date.precision == 'YEAR' for f in result.employments)


def test_months_to_years_do_not_truncate(calculate):
    result = calculate(make_cv(dict(start='2024-02', end='2026-08')))
    assert result.relevant_years == Decimal(31) / Decimal(12)

def test_dated_unspecified_position_counts_without_changing_type(calculate):
    cv = make_cv(dict(type='UNKNOWN',start='2022-01',end='2024-01'), dict(type='UNKNOWN',start='2023-01',end='2025-01'))
    for fact in cv.employments:
        fact.position_raw = 'Business Analyst'
    result = calculate(cv)
    assert result.complete and result.relevant_months == 37
    assert all(f.employment_type == 'UNKNOWN' for f in cv.employments)
    assert 'EMPLOYMENT_TYPE_UNSPECIFIED_COUNTED_DATED_POSITION' in result.warnings
def test_explicit_fullstack_alternative_does_not_require_resolving_other_branch(taxonomy):
    from app.domain.entity import EntityMention
    from app.domain.evidence import Evidence
    from app.domain.scoring import RoleWeights
    from app.services.temporal_engine.role_relevance import RoleResolver
    taxonomy.by_id['fullstack']={'concept_id':'fullstack','entity_type':'ROLE','canonical':'Fullstack Developer','aliases':['Full Stack Developer'],'group':None}
    def role(text, concept=None):
        return EntityMention(id=text,entity_type='ROLE',surface=text,concept_id=concept,normalization_method='EXACT' if concept else 'UNRESOLVED',evidence=Evidence(document_id='doc',text=text,start=0,end=len(text)))
    resolver=RoleResolver(taxonomy)
    required=role('Fullstack (hoặc Front-end + Back-end)')
    matched=resolver.resolve(role('Full Stack Developer','fullstack'),required,RoleWeights())
    assert matched.factor == 1
    assert matched.authority == 'EXPLICIT_ROLE_BRANCH'
    assert resolver.resolve(role('Frontend','Frontend'),required,RoleWeights()).factor is None
    assert resolver.resolve(role('Unknown Fullstack'),required,RoleWeights()).factor is None


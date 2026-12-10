"""B05 / P-TIME acceptance and negative controls, with immutable source dates."""
from datetime import date
from decimal import Decimal
import pytest
from app.services.temporal_engine import normalize_interval
from app.services.temporal_engine.dates import completed_months, month_boundary
from .conftest import value, make_cv

REF = date(2026, 10, 22)


@pytest.mark.parametrize('start,end,months,lower', [
    ('2020-01', '2020-12', 12, False),  # TIME-01
    ('2020', '2020', 0, True),         # TIME-02
    ('2019', '2021', 24, False),       # TIME-03, YEAR_RANGE_DIFFERENCE_V1 (16/11/2026)
    ('2019', 'Present', 81, True),     # TIME-04
    ('2030-01', '2035-01', 0, False),  # TIME-05
    ('2024-01', '2030-01', 33, False), # TIME-06
    ('2026-10', 'Present', 0, False),  # TIME-07
    ('2019', '2021-01', 13, True),     # TIME-11
    ('2019-06', '2021', 19, True),
])
def test_time01_to07_time11_boundaries(start, end, months, lower):
    left, right = value(start), value(end)
    original = (left.model_dump(), right.model_dump())
    result = normalize_interval(left, right, reference_date=REF)
    assert result.raw_months == months
    assert result.bound_kind == ('LOWER_BOUND' if lower else 'EXACT')
    assert (left.model_dump(), right.model_dump()) == original
    if lower:
        assert any('LOWER_BOUND' in code for code in result.warnings)
    if start.startswith('2030'):
        assert 'FUTURE_INTERVAL_ZERO' in result.warnings
    if end.startswith('2030'):
        assert 'FUTURE_END_CAPPED' in result.warnings


@pytest.mark.parametrize('ref,months', [(date(2026,1,1),72), (REF,81)])
def test_time04_year_present_any_reference(ref, months):
    result = normalize_interval(value('2019'), value('Present'), reference_date=ref)
    assert result.raw_months == months
    assert date.fromordinal(result.start) == date(2019,12,31)
    assert date.fromordinal(result.end) == ref


@pytest.mark.parametrize('day', [1, 22])
@pytest.mark.parametrize('end', ['Present', '2026-10', '2030-01'])
def test_time07_current_month_never_counted(day, end):
    result = normalize_interval(value('2026-09'), value(end), reference_date=date(2026,10,day))
    assert result.raw_months == 1
    assert date.fromordinal(result.end) == date(2026,10,1)
    # Negative control: a fixed completed September endpoint is still inclusive.
    assert normalize_interval(value('2026-09'), value('2026-09'), reference_date=REF).raw_months == 1


@pytest.mark.parametrize('start,end,months,days', [
    ('2023-02-28','2023-03-28',1,28),
    ('2023-01-30','2023-02-28',1,29),
    ('2023-01-31','2023-02-28',1,28),
    ('2023-01-31','2023-03-30',1,58),
    ('2023-01-31','2023-03-31',2,59),
    ('2024-01-31','2024-02-29',1,29),
    ('2024-02-29','2025-02-28',12,365),
    ('2023-02-28','2023-03-27',0,27),
])
def test_time08_time09_original_anchor_and_negative_control(start,end,months,days,calculate):
    result = normalize_interval(value(start),value(end),reference_date=REF)
    assert (result.raw_months,result.raw_days) == (months,days)
    assert calculate(make_cv(dict(start=start,end=end))).known_months == months


def test_time09_no_end_of_month_drift():
    anchor = date(2023,1,30)
    assert month_boundary(anchor,1) == date(2023,2,28)
    assert month_boundary(anchor,2) == date(2023,3,30)
    assert month_boundary(date(2023,2,28),1) == date(2023,3,28)


def test_time10_union_gaps_and_weight_changes(calculate):
    result = calculate(make_cv(
        dict(role='Backend',start='2023-01-30',end='2023-02-28'),
        dict(role='Frontend',start='2023-02-28',end='2023-03-30'),
        dict(role='Backend',start='2023-04-01',end='2023-04-30'),
    ),role='Backend')
    # ROLE_CREDIT_TIERS_V1 (user decision 20/11/2026): same group 0.25, related 0.5, narrower 0.7, semantic 0.25.
    assert result.known_months == Decimal('1.25')
    assert any(a.end < b.start for a,b in zip(result.segments,result.segments[1:]))


@pytest.mark.parametrize('start,end,warning', [
    ('2021','2019','REVERSED_INTERVAL'),
    ('2021-02','2021-01','REVERSED_INTERVAL'),
    ('2021-01-02','2021-01-01','REVERSED_INTERVAL'),
    (None,'2021','MISSING_DATE'), ('?','2021','UNKNOWN_DATE'),
])
def test_time11_unresolved_is_not_zero(start,end,warning):
    result = normalize_interval(value(start),value(end),reference_date=REF)
    assert result.raw_months is None and warning in result.warnings


def test_time02_zero_has_lower_bound_metadata(calculate):
    result = calculate(make_cv(dict(start='2020',end='2020')))
    assert result.relevant_months == 0
    assert result.employments[0].interval.bound_kind == 'LOWER_BOUND'
    assert 'COARSE_INTERVAL_LOWER_BOUND_ZERO' in result.warnings
    # Generic management revises role authority; existing zero/bound assertions remain.
    assert result.engine_version == 'temporal-engine-v1.9.0'


def test_future_max_calendar_year_does_not_overflow():
    result=normalize_interval(value('2024-01'),value('9999-12'),reference_date=REF)
    assert result.raw_months == 33 and 'FUTURE_END_CAPPED' in result.warnings


def test_current_year_uncertainty_is_not_proof_of_wholly_future_employment():
    result=normalize_interval(value('2026'),value('Present'),reference_date=REF)
    assert result.raw_months==0 and result.bound_kind=='LOWER_BOUND'
    assert 'COARSE_INTERVAL_LOWER_BOUND_ZERO' in result.warnings
    assert 'FUTURE_INTERVAL_ZERO' not in result.warnings

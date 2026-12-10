# P-TIME replaces old MONTH exclusive/YEAR exact and undefined mixed policies.
from datetime import date

import pytest

from app.services.temporal_engine import normalize_interval
from .conftest import value, make_cv


@pytest.mark.parametrize('start,end,months', [
    ('2024-09', '2026-09', 24), ('2022-01', '2024-01', 25),
    ('2024-02', '2026-08', 31), ('2023-02', '2026-08', 43),
    ('2022', '2024', 24), ('2024-01', '2024-01', 1),  # YEAR_RANGE_DIFFERENCE_V1 (16/11/2026)
])
def test_closed_open_month_difference(start, end, months):
    left, right = value(start), value(end)
    before = (left.model_dump(), right.model_dump())
    result = normalize_interval(left, right, reference_date=date(2026, 9, 1))
    assert result.raw_months == months
    assert (left.model_dump(), right.model_dump()) == before


@pytest.mark.parametrize('start,end,code', [
    (None, None, 'MISSING_DATE'), ('2022', None, 'MISSING_DATE'),
    ('?', '2024', 'UNKNOWN_DATE'), ('2022', '?', 'UNKNOWN_DATE'),
    ('2024-01', '2022-01', 'REVERSED_INTERVAL'),
    ('Present', '2024', 'PRESENT_START_UNDEFINED'),
])
def test_unknown_is_not_zero(start, end, code):
    result = normalize_interval(value(start), value(end), reference_date=date(2026, 9, 1))
    assert result.raw_months is result.raw_days is None
    assert code in result.warnings


def test_present_explicit_reference_and_no_mutation():
    start, end = value('2024-01'), value('Present')
    first = normalize_interval(start, end, reference_date=date(2026, 1, 1))
    assert first.raw_months == 24
    assert normalize_interval(start, end, reference_date=date(2026, 2, 1)).raw_months == 25
    assert end.is_present and end.precision == 'UNKNOWN' and end.year is None


def test_exact_days_without_invented_month_conversion(calculate):
    result = calculate(make_cv(dict(start='2024-02-28', end='2024-03-01')))
    assert result.relevant_days == 2
    assert result.relevant_months == result.relevant_years == 0
    assert 'DAY_TO_MONTH_UNDEFINED' not in result.warnings


@pytest.mark.parametrize('start,reference,warning', [
    ('2024', date(2026, 9, 1), 'YEAR_PRECISION_LOWER_BOUND'),
])
def test_unspecified_partial_period_not_rounded(start, reference, warning):
    result = normalize_interval(value(start), value('Present'), reference_date=reference)
    assert result.raw_months == 20 and warning in result.warnings
    assert result.bound_kind == 'LOWER_BOUND'


def test_present_day_and_year_supported_at_defined_precision():
    assert normalize_interval(value('2024-02-28'), value('Present'), reference_date=date(2024, 3, 1)).raw_days == 2
    assert normalize_interval(value('2024'), value('Present'), reference_date=date(2026, 1, 1)).raw_months == 12


def test_explicit_date_required():
    with pytest.raises(ValueError, match='reference_date'):
        normalize_interval(value('2022'), value('2024'), reference_date=None)


def test_mixed_precision_aggregation_is_not_double_counted(calculate):
    result = calculate(make_cv(dict(start='2022', end='2024'), dict(start='2023-01', end='2025-01')))
    assert [f.interval.raw_months for f in result.employments] == [24, 25]  # YEAR_RANGE_DIFFERENCE_V1 (16/11/2026)
    assert result.complete and result.relevant_months == result.known_months == 37
    assert 'MIXED_INTERVAL_PRECISION_UNDEFINED' not in result.warnings


@pytest.mark.parametrize("day", [1, 2, 22, 30])
def test_present_counts_completed_months_on_every_day(day):
    result = normalize_interval(value("2024-01"), value("Present"), reference_date=date(2026, 9, day))
    assert result.raw_months == 32


@pytest.mark.parametrize('start,end,months', [('2014', '2015', 12), ('2015', '2018', 36)])
def test_year_range_counts_year_difference(start, end, months):
    """16/11/2026 user decision YEAR_RANGE_DIFFERENCE_V1: 'Y1 - Y2' counts Y2 - Y1 years."""
    result = normalize_interval(value(start), value(end), reference_date=date(2026, 9, 1))
    assert result.raw_months == months and result.bound_kind == 'EXACT'
    assert 'YEAR_RANGE_DIFFERENCE_V1' in result.warnings

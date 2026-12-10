from decimal import Decimal

import pytest

from .conftest import make_cv


@pytest.mark.parametrize('start,end,months', [
    ('2025-01-31', '2025-02-28', 1),
    ('2024-01-31', '2024-02-29', 1),
    ('2025-01-31', '2025-03-31', 2),
    ('2025-01-15', '2025-02-14', 0),
    ('2025-01-15', '2025-02-15', 1),
    ('2025-01-15', '2025-03-14', 1),
])
def test_completed_months_preserve_evidence(calculate, start, end, months):
    cv = make_cv(dict(start=start, end=end))
    original = cv.model_dump()
    result = calculate(cv)
    assert result.known_months == months
    assert result.employments[0].interval.raw_months == months
    assert result.employments[0].start_date == cv.employments[0].start_date
    assert cv.model_dump() == original


def test_changing_factor_uses_minimum_across_completed_month(calculate):
    result = calculate(make_cv(
        dict(role='Backend', start='2025-01-01', end='2025-01-16'),
        dict(role='Frontend', start='2025-01-16', end='2025-02-01'),
    ), role='Backend')
    # ROLE_CREDIT_TIERS_V1 (user decision 20/11/2026): same group 0.25, related 0.5, narrower 0.7, semantic 0.25.
    assert result.known_months == Decimal('0.25')
    assert [segment.contribution for segment in result.segments] == [1, Decimal('0.25')]
    assert sum(segment.weighted_months for segment in result.segments) == Decimal('0.25')


def test_unknown_gap_cannot_complete_a_month(calculate):
    result = calculate(make_cv(
        dict(start='2025-01-01', end='2025-01-16'),
        dict(type='UNKNOWN', start='2025-01-16', end='2025-02-01'),
        dict(start='2025-02-01', end='2025-03-01'),
    ))
    assert not result.complete
    assert result.known_months == 1


def test_day_and_month_intervals_share_union(calculate):
    result = calculate(make_cv(
        dict(start='2025-01', end='2025-03'),
        dict(start='2025-02-01', end='2025-04-01'),
    ))
    assert result.complete and result.known_months == 3
    assert [fact.start_date.precision for fact in result.employments] == ['MONTH', 'DAY']


def test_max_overlap_is_resolved_before_month_minimum(calculate):
    result = calculate(make_cv(
        dict(role='Frontend', start='2025-01-01', end='2025-02-01'),
        dict(role='Backend', start='2025-01-01', end='2025-01-16'),
    ), role='Backend')
    # ROLE_CREDIT_TIERS_V1 (user decision 20/11/2026): same group 0.25, related 0.5, narrower 0.7, semantic 0.25.
    assert result.known_months == Decimal('0.25')
    assert [segment.contribution for segment in result.segments] == [1, Decimal('0.25')]


def test_year_and_day_intervals_share_union(calculate):
    result = calculate(make_cv(dict(start='2024', end='2025'),
                               dict(start='2024-07-01', end='2025-02-01')))
    assert result.complete and result.known_months == 13  # YEAR_RANGE_DIFFERENCE_V1 (16/11/2026)

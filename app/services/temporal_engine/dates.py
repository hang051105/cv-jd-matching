"""Closed-open calendar intervals, retaining original precision on employment facts."""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from app.domain.common import DateValue
from .models import TemporalInterval


def month_boundary(start: date, offset: int) -> date:
    """Same-day anniversary, clamped in the target month from the original anchor."""
    year, month = divmod(start.year * 12 + start.month - 1 + offset, 12)
    month += 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def completed_months(start: date, end: date) -> int:
    months = (end.year - start.year) * 12 + end.month - start.month
    if months > 0 and month_boundary(start, months) > end:
        months -= 1
    return max(0, months)


def normalize_interval(start: DateValue | None, end: DateValue | None, *, reference_date: date) -> TemporalInterval:
    if type(reference_date) is not date:
        raise ValueError('reference_date must be an explicit date')
    if start is None or end is None:
        return TemporalInterval(warnings=['MISSING_DATE'])
    start = DateValue.model_validate(start.model_dump())
    end = DateValue.model_validate(end.model_dump())
    if start.is_present:
        return TemporalInterval(warnings=['PRESENT_START_UNDEFINED'])
    if start.precision == 'UNKNOWN' or (end.precision == 'UNKNOWN' and not end.is_present):
        return TemporalInterval(warnings=['UNKNOWN_DATE'])
    if start.precision == 'YEAR' and end.precision == 'YEAR' and not end.is_present and start.year != end.year:
        # A same-year range ('2020 - 2020') keeps the conservative lower bound below.
        # YEAR_RANGE_DIFFERENCE_V1 (user decision 16/11/2026): a year-only range
        # 'Y1 - Y2' counts Y2 - Y1 whole years, the way a recruiter reads it.
        if start.year > end.year:
            return TemporalInterval(basis='DAY', start=date(start.year, 1, 1).toordinal(),
                end=date(end.year, 1, 1).toordinal(), warnings=['REVERSED_INTERVAL'])
        left, right = date(start.year, 1, 1), date(end.year, 1, 1)
        warnings = ['YEAR_RANGE_DIFFERENCE_V1']
        if right > reference_date:
            right = max(left, reference_date)
            warnings.append('FUTURE_END_CAPPED')
        return TemporalInterval(basis='DAY', start=left.toordinal(), end=right.toordinal(), bound_kind='EXACT',
            raw_months=Decimal(completed_months(left, right)), raw_days=None, warnings=warnings)
    warnings = []
    lower_bound = start.precision == 'YEAR' or end.precision == 'YEAR' or (
        not end.is_present and start.precision != end.precision)
    if start.precision == 'YEAR' or end.precision == 'YEAR':
        warnings.append('YEAR_PRECISION_LOWER_BOUND')
    if not end.is_present and start.precision != end.precision:
        warnings.append('MIXED_PRECISION_LOWER_BOUND')
    left = date(start.year, 12, 31) if start.precision == 'YEAR' else _calendar_date(start)
    if not end.is_present:
        # Reject genuinely reversed source ranges before conservative conversion.
        latest_end = _latest_date(end)
        if _calendar_date(start) > latest_end:
            return TemporalInterval(basis='DAY', start=left.toordinal(), end=latest_end.toordinal(),
                warnings=['REVERSED_INTERVAL'])
        if end.precision == 'MONTH' and (end.year, end.month) >= (reference_date.year, reference_date.month):
            right = date(reference_date.year, reference_date.month, 1)
            warnings.append('FUTURE_END_CAPPED')
        else:
            right = _next_month(end.year, end.month) if end.precision == 'MONTH' else _calendar_date(end)
    else:
        right = reference_date
    month_cap = start.precision == 'MONTH' or end.precision == 'MONTH'
    cap = date(reference_date.year, reference_date.month, 1) if month_cap else reference_date
    if end.is_present or right > cap:
        if not end.is_present:
            warnings.append('FUTURE_END_CAPPED')
        right = cap
    if left > reference_date:
        warnings.append('FUTURE_INTERVAL_ZERO' if _calendar_date(start) > reference_date else 'COARSE_INTERVAL_LOWER_BOUND_ZERO')
        lower_bound = lower_bound or start.precision == 'YEAR'
        right = left
    elif right < left:
        # Coarse endpoints can overlap despite latest-start > earliest-end.
        warnings.append('COARSE_INTERVAL_LOWER_BOUND_ZERO')
        right = left
        lower_bound = True
    return TemporalInterval(basis='DAY', start=left.toordinal(), end=right.toordinal(),
        bound_kind='LOWER_BOUND' if lower_bound else 'EXACT',
        raw_months=Decimal(completed_months(left, right)),
        raw_days=(right - left).days if start.precision == 'DAY' else None,
        warnings=warnings)


def _calendar_date(value: DateValue) -> date:
    return date(value.year, value.month or 1, value.day or 1)


def _next_month(year: int, month: int) -> date:
    return date(year + (month == 12), month % 12 + 1, 1)


def _latest_date(value: DateValue) -> date:
    if value.precision == 'YEAR':
        return date(value.year, 12, 31)
    if value.precision == 'MONTH':
        return date(value.year, value.month, monthrange(value.year, value.month)[1])
    return _calendar_date(value)

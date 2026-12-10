"""Deterministic closed-open segmentation, taking the maximum active weight."""
from collections import defaultdict
from decimal import Decimal
from datetime import date

from .dates import completed_months, month_boundary

from .models import EmploymentTemporal, OverlapSegment


def union_segments(facts: list[EmploymentTemporal]) -> list[OverlapSegment]:
    events = defaultdict(list)
    for fact in facts:
        interval = fact.interval
        if fact.disposition == 'INCLUDED' and interval.start < interval.end:
            events[interval.start].append((True, fact))
            events[interval.end].append((False, fact))
    active, result = {}, []
    positions = sorted(events)
    for i, point in enumerate(positions[:-1]):
        for adding, fact in events[point]:
            if adding:
                active[fact.employment_id] = fact
            else:
                active.pop(fact.employment_id, None)
        if not active:
            continue
        end = positions[i + 1]
        factor = max(f.effective_contribution for f in active.values())
        basis = 'DAY'
        amount = Decimal(end - point) * factor
        result.append(OverlapSegment(basis=basis, start=point, end=end,
            employment_ids=sorted(active), winning_employment_ids=sorted(k for k, f in active.items() if f.effective_contribution == factor),
            contribution=factor, weighted_months=Decimal(0),
            weighted_days=amount if basis == 'DAY' else None))
    # Connected coverage retains its original month anchor across factor changes.
    first = 0
    while first < len(result):
        last = first
        while last + 1 < len(result) and result[last].end == result[last + 1].start:
            last += 1
        anchor = date.fromordinal(result[first].start)
        end_date = date.fromordinal(result[last].end)
        cursor = first
        for offset in range(completed_months(anchor, end_date)):
            left = month_boundary(anchor, offset).toordinal()
            right = month_boundary(anchor, offset + 1).toordinal()
            while result[cursor].end <= left:
                cursor += 1
            covering = cursor
            factor = result[covering].contribution
            while result[covering].end < right:
                covering += 1
                factor = min(factor, result[covering].contribution)
            # Attribute the completed month's credit to its final overlap segment.
            result[covering].weighted_months += factor
        first = last + 1
    return result

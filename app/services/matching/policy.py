"""Categorical policy only. No evidence/concept/scoring weights."""
from decimal import Decimal

DEGREE_ORDER = ('Trung cấp', 'Cao đẳng', 'Đại học', 'Thạc sĩ', 'Tiến sĩ')
STATUS_ORDER = {'SATISFIED': 0, 'PARTIAL': 1, 'UNKNOWN': 2, 'MISSING': 3}
ASSERTION_ORDER = {'USED': 0, 'OBTAINED': 0, 'STATED': 1, 'LEARNING': 2,
    'ASPIRATIONAL': 2, 'PREPARING': 2, 'STUDYING': 3, 'UNKNOWN': 4, 'NEGATED': 5}
METHOD_ORDER = {'EXACT': 0, 'ALIAS': 0, 'ORDINAL': 0, 'GROUP': 1, 'SEMANTIC': 2, 'UNRESOLVED': 3}


def numeric_satisfies(value, constraint):
    value, threshold = Decimal(str(value)), Decimal(str(constraint.value))
    return {'EQ': lambda: value == threshold, 'GT': lambda: value > threshold,
        'GTE': lambda: value >= threshold, 'LT': lambda: value < threshold,
        'LTE': lambda: value <= threshold,
        'BETWEEN': lambda: threshold <= value <= Decimal(str(constraint.upper_value))}[constraint.comparator.value]()


def skill_status(mention, link, *, equivalent=False, soft=False, used_is_local=False):
    assertion = mention.assertion.value
    if assertion == 'NEGATED':
        return 'MISSING'
    if assertion in ('LEARNING', 'ASPIRATIONAL'):
        return 'PARTIAL'
    if assertion == 'USED' and not used_is_local:
        return 'UNKNOWN'
    if assertion not in ('USED', 'STATED'):
        return 'UNKNOWN'
    if link.method in ('EXACT', 'ALIAS'):
        return 'SATISFIED'
    return 'SATISFIED' if equivalent and link.equivalent and not soft else 'PARTIAL'


def expression_status(kind, children):
    states={child.status for child in children}
    if not states or not states<={'SATISFIED','PARTIAL','MISSING','UNKNOWN'}:
        return 'UNKNOWN',['EXPRESSION_AGGREGATE_STATUS_UNSPECIFIED']
    if kind=='ALL_OF':
        # One known false conjunct is decisive. Otherwise genuinely unknown
        # evidence remains unknown; this function never invents numeric credit.
        if 'MISSING' in states:return 'MISSING',[]
        if 'UNKNOWN' in states:return 'UNKNOWN',['EXPRESSION_CHILD_EVIDENCE_UNRESOLVED']
        return ('PARTIAL' if 'PARTIAL' in states else 'SATISFIED'),[]
    if kind in ('ANY_OF','OPEN_ANY_OF'):
        if 'SATISFIED' in states:return 'SATISFIED',[]
        if 'UNKNOWN' in states:return 'UNKNOWN',['EXPRESSION_CHILD_EVIDENCE_UNRESOLVED']
        return ('PARTIAL' if 'PARTIAL' in states else 'MISSING'),[]
    return 'UNKNOWN', ['EXPRESSION_AGGREGATE_STATUS_UNSPECIFIED']

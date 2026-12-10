"""ROLE_CREDIT_TIERS_V1 (user decision 20/11/2026)."""
from decimal import Decimal
from types import SimpleNamespace

from app.domain.scoring import RoleWeights
from app.services.role_credit import credited_months
from app.services.role_titles import grade_variant


def result(*tiers, known=Decimal(1)):
    return SimpleNamespace(known_months=known,
                           role_credit_tiers=dict(policy='ROLE_CREDIT_TIERS_V1',
                                                  tiers=[dict(weight=str(w), months=str(m)) for w, m in tiers]))


def test_decided_weights():
    w = RoleWeights()
    assert (w.exact, w.narrower, w.related, w.broader, w.same_group, w.semantic) == (1, .7, .5, .4, .25, .25)
    assert (w.allowed_related, w.allowed_semantic) == (.85, .5)


def test_broader_title_never_reaches_full_credit():
    # 6 years as a broader 'Software Developer' for '1 year Frontend'.
    assert credited_months(result(('0.4', 73)), 12) == Decimal('4.8')        # score 0.4


def test_best_tier_wins_lower_tiers_do_not_add():
    # 6 months exact + 3 years same-group for a 1-year requirement.
    assert credited_months(result(('1', 6), ('0.25', 42)), 12) == Decimal(6)  # score 0.5


def test_exact_tier_is_not_truncated_for_strict_minimum():
    # 'more than 1 year' with 2 years in the required role must stay above 12.
    assert credited_months(result(('1', 24)), 12) == Decimal(24)


def test_without_tiers_the_measured_total_is_used():
    assert credited_months(SimpleNamespace(known_months=Decimal(30), role_credit_tiers=None), 12) == Decimal(30)


def test_grade_is_not_a_specialty():
    assert grade_variant(['Senior BA', 'Senior Business Analyst'], ['Business Analyst'])
    assert grade_variant(['Frontend Developer (Junior)'], ['Frontend Developer'])
    assert not grade_variant(['Agile Business Analyst'], ['Business Analyst'])

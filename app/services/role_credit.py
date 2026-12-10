"""ROLE_CREDIT_TIERS_V1 (user decision 20/11/2026): credited months for a role duration.

Shared by matching (status) and scoring (score); it only reads the measured
tiers recorded by the temporal engine and never measures time itself.
"""
from decimal import Decimal

POLICY = 'ROLE_CREDIT_TIERS_V1'


def credited_months(result, required_months):
    """Months credited towards a minimum role-duration requirement.

    The full-credit tier (the required title, an alias or a reviewed equivalent)
    counts as measured. A lower tier w earns at most w x R, so a title that is not
    the required one never reaches full credit however long it was held: six years
    as a broader 'Software Developer' for '1 year Frontend' is 0.4 x 12 months.
    Credit is the best tier, each tier counting months held at that tier or better.
    """
    tiers = getattr(result, 'role_credit_tiers', None)
    if not tiers or result.known_months is None:
        return result.known_months
    required = Decimal(str(required_months))
    credit = Decimal(0)
    for row in tiers['tiers']:
        weight, held = Decimal(row['weight']), Decimal(row['months'])
        credit = max(credit, held if weight >= 1 else weight * min(required, held))
    return credit

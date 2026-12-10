from datetime import date
from decimal import Decimal

from app.domain.scoring import ScoringConfig
from app.services.temporal_engine import TemporalEngine
from .conftest import make_cv, requirement


def test_industry_alternatives_filter_each_employment(taxonomy):
    constraint, mentions = requirement(role='BA', industry='Banking')
    banking = mentions[-1]
    education = banking.model_copy(update={'id':'jd-education', 'surface':'Education', 'concept_id':'Education'})
    constraint.industry_mention_id = None
    cv = make_cv(dict(industry='Banking', start='2020-01', end='2022-01'),
                 dict(industry='Education', start='2022-01', end='2024-01'))
    result = TemporalEngine(taxonomy).calculate(cv, constraint, jd_mentions=[*mentions, education],
        jd_taxonomy_version='test-version', scoring_config=ScoringConfig(), reference_date=date(2026, 10, 14),
        industry_mention_groups=[[banking.id, education.id]])
    assert result.known_months == Decimal(49)
    assert result.complete
    assert result.industry_mention_groups == [[banking.id, education.id]]


def test_other_job_cannot_supply_missing_industry_years(taxonomy):
    constraint, mentions = requirement(role='BA', industry='Banking')
    cv = make_cv(dict(industry='Banking', start='2020-01', end='2021-01'),
                 dict(industry='Education', start='2021-01', end='2026-01'))
    result = TemporalEngine(taxonomy).calculate(cv, constraint, jd_mentions=mentions,
        jd_taxonomy_version='test-version', scoring_config=ScoringConfig(), reference_date=date(2026, 10, 14))
    assert result.known_months == Decimal(13)
    assert not result.complete
    assert result.relevant_years is None

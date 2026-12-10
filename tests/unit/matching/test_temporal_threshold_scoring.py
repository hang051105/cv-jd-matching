import pytest
from decimal import Decimal

from app.domain.common import DateValue
from app.domain.scoring import ScoringConfig
from app.services.scoring import ScoringEngine
from app.services.processing.engine_pipeline import resolve_runtime_scores
from .test_matching_experience import experience, jobs


# P-TIME defines a YEAR→Present conservative bound; it is no longer unsupported.
@pytest.mark.parametrize('kind,months', [('FULL_TIME', 32), ('INTERNSHIP', 25)])
def test_coarse_present_duration_supported_without_intern_inflation(run, kind, months):
    cv = jobs(dict(), dict(type=kind))
    cv.employments[1].start_date = DateValue(raw='2024', year=2024, precision='YEAR')
    cv.employments[1].end_date = DateValue(raw='Present', precision='UNKNOWN', is_present=True)
    jd = experience()
    matching = run(jd, cv)
    assert matching.audit['clause:clause'].temporal.known_months == months
    scores = resolve_runtime_scores(ScoringEngine().score(matching, ScoringConfig(), config_version='1', jd_metadata=jd))
    assert scores.final_score == 100


@pytest.mark.parametrize('comparator,expected', [('GTE','1'),('GT','.95'),('BETWEEN','1')])
def test_time12_exact_threshold_through_match_score_resolver_explanation(run, comparator, expected):
    """DAY exact 24-month fixture isolates GT=.95 and BETWEEN minimum policy."""
    from app.services.explanation import ExplanationService
    cv=jobs(dict(start='2024-01-01',end='2026-01-01'))
    jd=experience(comparator,years=2)
    original=(cv.model_dump(),jd.model_dump())
    matching=run(jd,cv)
    temporal=matching.audit['clause:clause'].temporal
    assert temporal.known_months == 24
    assert temporal.engine_version == 'temporal-engine-v1.9.0'
    raw=ScoringEngine().score(matching,ScoringConfig(),config_version='1',jd_metadata=jd)
    scores=resolve_runtime_scores(raw)
    assert scores.requirement_scores[0].score == Decimal(expected)
    assert scores.final_score == Decimal(expected)*100
    explanation=ExplanationService().explain(matching,scores,jd=jd,cv=cv)
    explained=explanation.requirement_explanations[0].metadata['temporal']
    assert explained['engine_version'] == temporal.engine_version
    assert explained['known_months'] == '24.0' or explained['known_months'] == '24'
    assert (cv.model_dump(),jd.model_dump()) == original

from decimal import Decimal
import pytest
from app.domain.scoring import ScoringConfig
from app.services.scoring import ScoringEngine
from app.services.processing.engine_pipeline import resolve_runtime_scores
from .conftest import mention, jd_of, cv_of

@pytest.mark.parametrize('present,expected', [(False, Decimal(0)), (True, Decimal(1))])
def test_plain_language_presence_stays_active_and_weighted(run, present, expected):
    jd = jd_of(mention('English', 'LANGUAGE'), category='language')
    cv = cv_of(*([mention('English', 'LANGUAGE', assertion='STATED')] if present else []))
    matching = run(jd, cv)
    scores = resolve_runtime_scores(ScoringEngine().score(matching, ScoringConfig(), config_version='v1', jd_metadata=jd))
    category = next(c for c in scores.category_scores if c.category == 'language')
    assert category.active and category.score == expected
    assert category.effective_weight > 0
    assert scores.final_score == expected * 100
    assert not scores.requirement_scores[0].inputs.get('excluded_from_total')

def test_no_language_criterion_stays_inactive(run):
    jd = jd_of(mention('Python'))
    matching = run(jd, cv_of())
    scores = resolve_runtime_scores(ScoringEngine().score(matching, ScoringConfig(), config_version='v1', jd_metadata=jd))
    language = next(c for c in scores.category_scores if c.category == 'language')
    assert not language.active and language.effective_weight == 0

def test_missing_language_remains_in_category_weight_denominator(run):
    from app.domain.requirement import RequirementClause,RequirementExpression
    technical = jd_of(mention('Python'))
    language = jd_of(mention('English', 'LANGUAGE'), category='language')
    language.requirement_atoms[0].id = 'english-atom'
    technical.mentions += language.mentions
    technical.requirement_atoms += language.requirement_atoms
    technical.requirement_clauses.append(RequirementClause(id='english-clause', requiredness='REQUIRED', expression=RequirementExpression(type='ATOM', atom_id='english-atom'), evidence=language.requirement_atoms[0].evidence))
    matching = run(technical, cv_of(mention('Python', assertion='USED')))
    scores = resolve_runtime_scores(ScoringEngine().score(matching, ScoringConfig(), config_version='v1', jd_metadata=technical))
    active = {c.category.value:c for c in scores.category_scores if c.active}
    assert set(active) == {'technical','language'}
    assert active['language'].score == 0
    assert active['language'].effective_weight == Decimal('0.125')
    assert active['technical'].effective_weight == Decimal('0.875')
    assert scores.final_score == Decimal('87.5')

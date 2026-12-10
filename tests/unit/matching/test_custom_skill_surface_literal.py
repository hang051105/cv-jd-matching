"""20/11/2026 SOURCE_SURFACE_LITERAL_V1 for recruiter-confirmed custom skills (JD069)."""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.jobs.custom_review import stamp_custom
from app.services.matching.literal import same_term
from .conftest import mention, cv_of
from .test_custom_requirements import custom_jd, score


@pytest.mark.parametrize('left,right', [
    ('Semantic Models', 'Semantic model'),
    ('Model Optimization', 'model\noptimisation'),
    ('Common Table Expressions (CTE)', 'CTEs'),
    ('Data modeling', 'data modelling'),
])
def test_same_term_in_another_surface_form(left, right):
    assert same_term(left, right)


@pytest.mark.parametrize('left,right', [
    ('Query optimization', 'query tuning'),
    ('Star Schema Design', 'star schema'),
    ('Complex joins', 'joins'),
])
def test_different_words_are_not_the_same_term(left, right):
    assert not same_term(left, right)


def test_confirmed_custom_skill_matches_its_plural_surface(taxonomy):
    jd = custom_jd()
    jd.mentions[0].surface = 'Semantic Models'
    jd.requirement_atoms[0].resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    candidate = mention('Semantic model', kind='CAPABILITY', assertion='STATED', method='UNRESOLVED')
    candidate.concept_id = None
    candidate.evidence.section = 'SKILLS'
    matching, result = score(taxonomy, jd, cv_of(candidate))
    assert result.requirement_scores[0].score == Decimal('0.85')
    assert 'SOURCE_SURFACE_LITERAL_V1' in next(iter(matching.audit.values())).warnings

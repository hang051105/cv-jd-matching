"""FULL-10 extraction through validation and hard-cap scoring."""
import pytest

from app.domain.common import DateValue
from app.domain.scoring import ScoringConfig
from app.services.jd_extractor import JDExtractor
from app.services.jobs.review_validation import validate_scoring_requirements
from app.services.scoring import ScoringEngine
from scripts.evaluation_integrity import text_document
from .test_matching_experience import jobs
from .conftest import cv_of


def pipeline(taxonomy, run, text, cv):
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    validate_scoring_requirements(jd)
    assert len(jd.requirement_atoms) == 1
    matched = run(jd, cv)
    scored = ScoringEngine().score(matched, ScoringConfig(), config_version='1', jd_metadata=jd)
    return jd.requirement_atoms[0], matched, scored.requirement_scores[0]


@pytest.mark.parametrize('text,comparator,years,score', [
    ('Less than 1 year experience as BA', 'LT', 5, 0),
    ('Less than 1 year experience as BA', 'LT', 1, 0),
    ('At most 1 year experience as BA', 'LTE', 1, 1),
    ('0-5 years experience as BA', 'BETWEEN', 5, 1),
    ('0-5 years experience as BA', 'BETWEEN', 6, 0),
])
def test_full10_hard_cap_from_source(taxonomy, run, text, comparator, years, score):
    atom, matched, scored = pipeline(taxonomy, run, text,
        jobs(dict(role='BA', start=f'{2026-years}-01-01', end='2026-01-01')))
    constraint = atom.experience_constraint.duration
    assert constraint.comparator == comparator
    assert constraint.value == (0 if comparator == 'BETWEEN' else 1)
    assert scored.score == score
    if comparator == 'BETWEEN':
        assert constraint.upper_value == 5


def test_full10_year_precision_cannot_prove_upper_bound(taxonomy, run):
    cv = jobs(dict(role='BA'))
    cv.employments[0].start_date = DateValue(raw='2024', year=2024, precision='YEAR')
    cv.employments[0].end_date = DateValue(raw='2024', year=2024, precision='YEAR')
    atom, matched, scored = pipeline(taxonomy, run, 'At most 1 year experience as BA', cv)
    assert scored.score is None
    assert 'EXPERIENCE_UPPER_BOUND_NOT_VERIFIED' in scored.diagnostics


def test_full10_zero_minimum_no_invented_one(taxonomy, run):
    atom, matched, scored = pipeline(taxonomy, run, 'At least 0 years experience as BA', cv_of())
    assert atom.experience_constraint.duration.value == 0
    assert scored.score == 1


def test_full10_fresher_no_experience_does_not_invent_minimum(taxonomy):
    text = 'Fresher. No experience required. Python required.'
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    assert not any(a.experience_constraint for a in jd.requirement_atoms)
    assert any(m.surface == 'Python' for m in jd.mentions)

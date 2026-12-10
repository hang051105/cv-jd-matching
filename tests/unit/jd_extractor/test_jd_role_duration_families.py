"""23/11/2026 user-approved extension of developer-role duration evidence.

Frontend Development <- Frontend/Fullstack Developer; Backend Development <-
Backend/Fullstack Developer; Mobile Application Development <- Mobile Developer.
Other roles never prove these durations.
"""
from datetime import date

import pytest

from scripts.evaluation_integrity import text_document
from tests.unit.jd_extractor.test_jd_review_flow import engine, extract  # noqa: F401  (fixture reuse)


def _score(engine, jd_text, title):
    from app.domain.scoring import ScoringConfig
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    jd = extract(engine, jd_text)
    cv = CVExtractor(engine.suggestions.taxonomy).extract(
        text_document('Work Experience\n' + title + ' at Acme\n01/2020 - 01/2023\nBuilt products.'), document_id='role-cv')
    matched = MatchingEngine(engine.suggestions.taxonomy).match(jd, cv, reference_date=date(2026, 11, 7))
    scored = ScoringEngine().score(matched, ScoringConfig(), config_version='1', jd_metadata=jd)
    return jd, cv, matched, scored


@pytest.mark.parametrize('jd_text,title', [
    ('Từ 1 năm kinh nghiệm Frontend.', 'Frontend Developer'),
    ('Từ 1 năm kinh nghiệm Frontend.', 'Fullstack Developer'),
    ('Từ 2 năm kinh nghiệm Backend.', 'Backend Developer'),
    ('Từ 2 năm kinh nghiệm Backend.', 'Fullstack Developer'),
    ('Tối thiểu 3 năm kinh nghiệm làm Mobile', 'Mobile Developer'),
])
def test_approved_role_family_proves_development_duration(engine, jd_text, title):
    from app.services.matching.role_skill_duration import FAMILY_POLICY
    jd, cv, matched, scored = _score(engine, jd_text, title)
    node = scored.requirement_scores[0]
    assert node.inputs['duration_policy'] == FAMILY_POLICY
    assert node.inputs['skill_duration_months'] == '37'
    assert scored.final_score == 100
    from app.services.explanation import ExplanationService
    explanation = ExplanationService().explain(matched, scored, jd=jd, cv=cv)
    assert explanation.requirement_explanations[0].template_key == 'VERIFIED_DEVELOPER_ROLE_DURATION'


@pytest.mark.parametrize('jd_text,title', [
    ('Từ 1 năm kinh nghiệm Frontend.', 'Backend Developer'),
    ('Từ 2 năm kinh nghiệm Backend.', 'Frontend Developer'),
    ('Tối thiểu 3 năm kinh nghiệm làm Mobile', 'Frontend Developer'),
    ('Từ 1 năm kinh nghiệm Frontend.', 'Project Manager'),
])
def test_other_roles_do_not_prove_the_family_duration(engine, jd_text, title):
    from app.services.matching.role_skill_duration import FAMILY_POLICY, POLICY
    _, _, matched, _ = _score(engine, jd_text, title)
    assert not any(FAMILY_POLICY in a.warnings or POLICY in a.warnings for a in matched.audit.values())

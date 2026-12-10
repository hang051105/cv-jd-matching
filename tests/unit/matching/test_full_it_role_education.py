"""FULL-03/04 source syntax and matching controls; no recruiter confirmation."""
import pytest

from app.services.role_spans import role_spans
from app.services.jd_extractor import JDExtractor
from scripts.evaluation_integrity import text_document
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from app.services.jobs.review_validation import validate_scoring_requirements, validate_interpretation
from .conftest import cv_of, mention
from .test_matching_experience import jobs


@pytest.mark.parametrize('connector', ['hoặc', 'hay', 'và', 'or', 'and'])
def test_role_conjunction_preserves_specialty_and_seniority(connector):
    text = f'2 năm Senior System Engineer/SRE {connector} Junior DevOps Engineer'
    titles = [text[a:b] for a,b in role_spans(text)]
    assert titles == ['Senior System Engineer', 'Junior DevOps Engineer']


def test_full04_degree_major_choices_stay_separate_in_matching_and_scoring(taxonomy, run):
    # Same degree/major boundary as vietjobs-5890e11f85473c9b9c66c83f.
    text = 'Tốt nghiệp Đại học, Cao đẳng hoặc tương đương các chuyên ngành Kế toán, Tài chính, Công nghệ thông tin.'
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    root = jd.requirement_clauses[0].expression
    assert root.type == 'ALL_OF'
    assert [c.type for c in root.children] == ['OPEN_ANY_OF', 'ANY_OF']
    validate_interpretation(jd, 'jd', text)
    validate_scoring_requirements(jd)
    atom_map = {a.id: a for a in jd.requirement_atoms}
    mention_map = {m.id: m for m in jd.mentions}
    for group, kind in zip(root.children, ['DEGREE', 'MAJOR']):
        assert {mention_map[mid].entity_type for c in group.children
                for mid in atom_map[c.atom_id].mention_ids} == {kind}
    major_only = cv_of(mention('Kế toán', kind='MAJOR', assertion='STATED'))
    matched = run(jd, major_only)
    degree_result = matched.requirement_matches[0].children[0]
    assert degree_result.status != 'SATISFIED'
    scored = ScoringEngine().score(matched, ScoringConfig(), config_version='1', jd_metadata=jd)
    assert scored.requirement_scores


def test_full04_real_degree_or_experience_does_not_get_rewritten(taxonomy):
    text = 'Đại học hoặc 5 năm kinh nghiệm làm việc.'
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    assert not any(c.expression.type == 'ALL_OF' and len(c.expression.children) == 2
                   for c in jd.requirement_clauses)


@pytest.mark.parametrize('text,expected', [
    ('At least 2 years experience as Backend or Frontend', {'Backend': 2, 'Frontend': 2}),
    ('At least 2 years experience as Backend or 5 years experience as Frontend', {'Backend': 2, 'Frontend': 5}),
    ('Từ 2 năm kinh nghiệm làm việc tại vị trí Backend hoặc Frontend', {'Backend': 2, 'Frontend': 2}),
])
def test_full03_complete_role_duration_choices(taxonomy, run, text, expected):
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    root = jd.requirement_clauses[0].expression
    assert root.type == 'ANY_OF'
    roles = {m.id: m for m in jd.mentions if m.entity_type == 'ROLE'}
    atoms = [a for a in jd.requirement_atoms if a.experience_constraint]
    assert len(atoms) == len(expected)
    actual = {roles[a.experience_constraint.role_mention_id].surface:
              a.experience_constraint.duration.value for a in atoms}
    assert actual == expected
    validate_scoring_requirements(jd)
    accounting = run(jd, jobs(dict(role='Accounting', start='2020-01-01', end='2025-01-01')))
    assert accounting.requirement_matches[0].status != 'SATISFIED'
    # Two overlapping one-year jobs cannot prove the two-year technical branch.
    overlap = run(jd, jobs(*[dict(role='Backend', start='2024-01-01', end='2025-01-01')]*2))
    assert overlap.requirement_matches[0].status != 'SATISFIED'
    full = run(jd, jobs(dict(role='Backend', start='2023-01-01', end='2026-01-01')))
    assert full.requirement_matches[0].status == 'SATISFIED'
    scored = ScoringEngine().score(full, ScoringConfig(), config_version='1', jd_metadata=jd)
    assert scored.requirement_scores[0].score == 1


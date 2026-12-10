"""Scoped source regressions; role syntax does not manufacture equivalence."""
import asyncio
import pytest

from app.services.role_spans import role_spans, role_list_connector
from app.services.jd_extractor import JDExtractor
from scripts.evaluation_integrity import text_document
from app.services.jobs.review_validation import validate_scoring_requirements
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from .conftest import cv_of, mention, VERSION
from .test_matching_experience import jobs


def test_explicit_similar_role_retains_specialization_span(taxonomy):
    text = 'Minimum of 02 -03 years of experience in HR analytics or a similar role.'
    assert [text[a:b] for a, b in role_spans(text)] == ['HR analytics']
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    roles = [m for m in jd.mentions if m.entity_type == 'ROLE']
    assert len(roles) == 1 and roles[0].surface == 'HR analytics'
    assert roles[0].normalization_method == 'UNRESOLVED'
    atoms = [a for a in jd.requirement_atoms if a.experience_constraint]
    assert len(atoms) == 1
    assert atoms[0].experience_constraint.role_mention_id == roles[0].id
    assert atoms[0].experience_constraint.duration.upper_value == 3
    assert atoms[0].unsupported_scope


@pytest.mark.parametrize('text', [
    '2 years of experience in HR analytics.',
    'Knowledge of HR analytics or a similar tool.',
    '2 years of experience in SQL and Python or a similar role.',
])
def test_similar_role_rule_has_explicit_bounded_source_cue(text):
    assert not role_spans(text)


@pytest.mark.parametrize('prefix,expected', [
    ('kinh nghiệm tại vị trí ', True), ('experience in positions: ', True),
    ('experience with ', False), ('', False),
    ('positions listed above. Experience with ', False),
    ('positions listed above\nExperience with ', False),
])
def test_comma_binding_needs_position_cue(prefix, expected):
    text = prefix + 'IT Admin, IT System Admin'
    a = text.index(',')
    b = text.index('IT System')
    assert role_list_connector(text, a, b) is expected


def test_explicit_management_title_requires_linked_dated_employment(taxonomy, run):
    # The basic role-duration contract already supports management titles.
    # A general claim or unrelated employment must not prove that duration.
    original_verify = taxonomy.repository.verify
    async def verify(metadata):
        return [*await original_verify(metadata), dict(concept_id='ROLE:Backend Manager',
            entity_type='ROLE', canonical='Backend Manager', aliases=[], group=None)]
    taxonomy.repository.verify = verify
    asyncio.run(taxonomy.refresh(VERSION))
    text = 'At least 2 years experience as Backend Manager'
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    validate_scoring_requirements(jd)
    claim = cv_of(mention('Backend Manager', 'ROLE', assertion='STATED'))
    unrelated = jobs(dict(role='Accounting', start='2020-01-01', end='2026-01-01'))
    exact = jobs(dict(role='Backend Manager', start='2023-01-01', end='2026-01-01'))
    for cv in [claim, unrelated]:
        assert run(jd, cv).requirement_matches[0].status != 'SATISFIED'
    undated = jobs(dict(role='Backend Manager', start=None, end=None))
    assert run(jd, undated).requirement_matches[0].status == 'PARTIAL'
    matched = run(jd, exact)
    assert matched.requirement_matches[0].status == 'SATISFIED'
    scored = ScoringEngine().score(matched, ScoringConfig(), config_version='1', jd_metadata=jd)
    assert scored.requirement_scores[0].score == 1


def test_dual_role_thresholds_are_local_and_need_both_dated_scopes(taxonomy, run):
    text = 'At least 2 years experience as Backend and at least 1 year experience as Frontend'
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    assert jd.requirement_clauses[0].expression.type == 'ALL_OF'
    constraints = [a.experience_constraint for a in jd.requirement_atoms]
    assert [c.duration.value for c in constraints] == [2, 1]
    assert all(c.role_mention_id for c in constraints)
    validate_scoring_requirements(jd)
    both = jobs(dict(role='Backend', start='2021-01-01', end='2023-01-01'),
                dict(role='Frontend', start='2023-01-01', end='2024-01-01'))
    matched = run(jd, both)
    assert matched.requirement_matches[0].status == 'SATISFIED'
    assert all(c.status == 'SATISFIED' for c in matched.requirement_matches[0].children)
    assert ScoringEngine().score(matched, ScoringConfig(), config_version='1',
                                jd_metadata=jd).requirement_scores[0].score == 1
    unrelated = jobs(dict(role='Accounting', start='2020-01-01', end='2026-01-01'))
    assert all(c.status != 'SATISFIED' for c in run(jd, unrelated).requirement_matches[0].children)
    overlap = jobs(dict(role='Backend', start='2022-01-01', end='2023-01-01'),
                   dict(role='Backend', start='2022-01-01', end='2023-01-01'),
                   dict(role='Frontend', start='2023-01-01', end='2024-01-01'))
    assert any(c.status != 'SATISFIED' for c in run(jd, overlap).requirement_matches[0].children)


@pytest.mark.parametrize('connector', ['followed by', 'and subsequently'])
def test_chronological_words_use_user_selected_independent_role_policy(taxonomy, connector):
    text = f'At least 2 years experience as Backend {connector} at least 1 year experience as Frontend'
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    assert not any(a.unsupported_scope for a in jd.requirement_atoms)
    validate_scoring_requirements(jd)
    assert any(r.details.get('policy')=='INDEPENDENT_ROLE_DURATIONS_V1' and not r.mandatory for r in jd.review_items)


def test_additional_quantity_is_preserved_without_discarding_progression(taxonomy):
    text = 'At least 2 years experience as Backend and 1 additional year experience as Frontend'
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    reviews = [r for r in jd.review_items if r.details.get('policy')=='INDEPENDENT_ROLE_DURATIONS_V1']
    assert reviews and not reviews[0].mandatory
    amounts = reviews[0].details['quantities']
    assert 'additional' in amounts[1]['raw']
    assert [a.experience_constraint.duration.value for a in jd.requirement_atoms]==[2,1]
    validate_scoring_requirements(jd)


@pytest.mark.parametrize('text', [
    'Có ít nhất 1 năm kinh nghiệm làm việc tại vị trí Backend, Frontend',
    'At least 1 year experience in positions: Backend, Frontend',
])
def test_comma_role_source_has_complete_branches_but_inferred_relation_stays_blocked(taxonomy, run, text):
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    atoms = [a for a in jd.requirement_atoms if a.experience_constraint]
    assert len(atoms) == 2
    assert all(a.experience_constraint.role_mention_id for a in atoms)
    assert all(a.experience_constraint.duration.value == 1 for a in atoms)
    assert jd.requirement_clauses[0].expression.type == 'AMBIGUOUS'
    assert any(r.mandatory for r in jd.review_items)
    unrelated = jobs(dict(role='Accounting', start='2020-01-01', end='2026-01-01'))
    assert run(jd, unrelated).requirement_matches[0].status != 'SATISFIED'


def test_unbound_multiple_roles_cannot_use_total_career_experience(taxonomy, run):
    text = 'At least 2 years experience involving Backend and Frontend'
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    atoms = [a for a in jd.requirement_atoms if a.experience_constraint]
    assert atoms and all(a.unsupported_scope for a in atoms)
    unrelated = jobs(dict(role='Accounting', start='2020-01-01', end='2026-01-01'))
    assert run(jd, unrelated).requirement_matches[0].status != 'SATISFIED'


@pytest.mark.parametrize('connector', ['followed by', 'and subsequently'])
def test_progression_review_survives_shared_role_alternative_expansion(taxonomy, connector):
    text = f'At least 2 years experience as Backend or Frontend {connector} at least 1 year experience as Backend'
    jd = JDExtractor(taxonomy).extract(text_document(text), document_id='jd', input_context='REQUIREMENTS')
    atoms = [a for a in jd.requirement_atoms if a.experience_constraint]
    assert len(atoms) == 3
    assert [a.experience_constraint.duration.value for a in atoms] == [2, 2, 1]
    assert all(a.unsupported_scope == 'QUANTITY_SCOPE_REQUIRES_REVIEW' for a in atoms)

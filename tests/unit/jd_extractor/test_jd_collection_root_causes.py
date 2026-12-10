"""Source-backed projections, not whole-JD accuracy labels.

FULL-02 confirms independent criteria retain their scopes; FULL-13 confirms
offered training is not candidate training competency. Original source rows
are preserved in the frozen lexical collection, rather than reconstructed.
"""
import asyncio
from tests.campaign_fixtures import CURRENT_TAXONOMY, source_input

import pytest

from app.services.jd_extractor import JDExtractor
from app.services.jd_extractor.structure import segment, requiredness
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document


def source(identifier):
    return source_input('test_jd_collection_root_causes', identifier)


def parts(text):
    return [(text[s.start:s.end], requiredness(text[s.start:s.end], s.section).value)
            for s in segment(text_document(text), input_context='REQUIREMENTS')]


def active_mentions(result):
    def atoms(node):
        return {node.atom_id} if node.atom_id else set().union(*(atoms(c) for c in node.children))
    active = set().union(*(atoms(c.expression) for c in result.requirement_clauses
                           if c.requiredness.value in ('REQUIRED', 'PREFERRED')))
    return {mid for a in result.requirement_atoms if a.id in active for mid in a.mention_ids}


@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(CURRENT_TAXONOMY)))


def test_independent_interest_and_certificate_lines_keep_scope():
    text = ('Knowledge of SQL and Python\nInterest or experience in security\n'
            'Microsoft certifications (not a must, but always a plus)')
    assert parts(text) == [(line, 'PREFERRED' if 'certifications' in line else 'REQUIRED')
                           for line in text.splitlines()]


def test_original_cloud_jd_does_not_attach_next_criterion():
    row = source('it_job_posting-e138ce4e320b5e87ef5517ec')
    spans = segment(text_document(row['text']), input_context=row['input_context'])
    strings = [row['text'][s.start:s.end] for s in spans]
    assert any(t.startswith('Interest or experience in security') for t in strings)
    assert any(t.startswith('Microsoft certifications') for t in strings)
    assert not any('security\nInterest' in t for t in strings)


def test_preferred_certificate_does_not_downgrade_explicit_neighbor():
    text = 'Must have Python and Microsoft certifications (not a must, but always a plus)'
    assert parts(text)[0][1] == 'REQUIRED'


def test_certificate_parenthesis_spacing_keeps_line_boundary():
    text = 'Knowledge of SQL\nMicrosoft certifications ( not a must, but always a plus )'
    assert len(parts(text)) == 2


@pytest.mark.parametrize('separator', [',', '/', ';', 'and', 'or', 'và', 'hoặc'])
def test_candidate_separator_optimization_preserves_objects_and_offsets(separator):
    from app.services.source_candidates import candidates
    text = f'Experience QuantumTool  {separator}  OtherTool'
    result = candidates(text)
    assert [text[c.start:c.end] for c in result] == ['QuantumTool', 'OtherTool']


def test_candidate_purpose_tail_preserves_named_object():
    from app.services.source_candidates import candidates
    text = 'Experience QuantumTool to ensure quality'
    result = candidates(text)
    assert [text[c.start:c.end] for c in result] == ['QuantumTool']


@pytest.mark.parametrize('separator', [', and', ', /', ', or', '; và', '/ hoặc'])
def test_adjacent_candidate_separators_do_not_become_object_text(separator):
    from app.services.source_candidates import candidates
    text = f'Experience QuantumTool{separator} OtherTool'
    assert [text[c.start:c.end] for c in candidates(text)] == ['QuantumTool', 'OtherTool']


def test_candidate_separator_and_tail_match_legacy_on_compact_inputs():
    import itertools
    import re
    from app.services.source_candidates import SEP, TAIL
    old_sep = re.compile(r'\s*(?:[,;/]|\b(?:và|hoặc|hay|and|or)\b)\s*', re.I)
    old_tail = re.compile(r'\s+(?:hoặc\s+)(?:ngành\s+)?(?:liên quan|tương đương)\b|\s+(?:or\s+)?(?:related|equivalent)\b|\s+(?:khi|để|nhằm|to ensure|in order to|is a plus|là lợi thế)\b', re.I)
    for gap, left, right, tail in itertools.product(['', ' ', '  ', '\t', '\n'],
            [',', '/', ';', 'and', 'or', 'và'], ['', 'and ', '/ ', 'or '],
            ['', ' to ensure quality', ' là lợi thế', ' or equivalent']):
        text = 'QuantumTool' + gap + left + gap + right + 'OtherTool' + tail
        assert [m.span() for m in SEP.finditer(text)] == [m.span() for m in old_sep.finditer(text)]
        assert [m.span() for m in TAIL.finditer(text)] == [m.span() for m in old_tail.finditer(text)]


def test_original_backend_one_language_is_a_choice_not_all(engine):
    row = source('vietjobs-a76a4abd05906a7f4e32fc7c')
    result = engine.extract(text_document(row['text']), document_id=row['id'], input_context=row['input_context'])
    clause = next(c for c in result.requirement_clauses
                  if any('ít nhất một ngôn ngữ' in e.text for e in c.evidence))
    assert clause.expression.type.value == 'ANY_OF'
    atoms = {a.id:a for a in result.requirement_atoms}
    selected = {mid for node in clause.expression.children for mid in atoms[node.atom_id].mention_ids}
    assert {m.surface for m in result.mentions if m.id in selected} == {
        'Java', 'Python', 'Node.js', 'PHP', 'Go', 'Ruby on Rails'}


@pytest.mark.parametrize('text', [
    'Ít nhất một năm kinh nghiệm với Python và SQL.',
    'Có kinh nghiệm Python và SQL.',
])
def test_one_year_or_plain_conjunction_does_not_become_choice(engine, text):
    result = engine.extract(text_document(text), document_id='one-year-control', input_context='REQUIREMENTS')
    assert result.requirement_clauses
    assert not any(c.expression.type.value == 'ANY_OF' for c in result.requirement_clauses)


def test_source_erp_preference_and_local_acronym_remain_correct(engine):
    row = source('vietjobs-0be829a91c49d951f77df321')
    result = engine.extract(text_document(row['text']), document_id=row['id'], input_context=row['input_context'])
    assert next(c for c in result.requirement_clauses
                if any('Bravo ERP' in e.text for e in c.evidence)).requiredness.value == 'PREFERRED'
    assert not any(m.surface == 'DA' and m.entity_type.value == 'INDUSTRY' for m in result.mentions)


def test_original_backend_explicit_advantage_is_preferred(engine):
    row = source('vietjobs-a76a4abd05906a7f4e32fc7c')
    result = engine.extract(text_document(row['text']), document_id=row['id'], input_context=row['input_context'])
    clauses = [c for c in result.requirement_clauses if any(e.text.endswith('là một lợi thế.') for e in c.evidence)]
    assert len(clauses) == 3
    assert all(c.requiredness.value == 'PREFERRED' for c in clauses)


def test_original_about_experience_advantage_does_not_change_mandatory_years(engine):
    row = source('tinix-7941ac33445a3f173b4d985d')
    result = engine.extract(text_document(row['text']), document_id=row['id'], input_context=row['input_context'])
    assert next(c for c in result.requirement_clauses
                if any('về ReactJS hoặc Angular' in e.text for e in c.evidence)).requiredness.value == 'PREFERRED'
    assert next(c for c in result.requirement_clauses
                if any('Có 2 năm kinh nghiệm' in e.text for e in c.evidence)).requiredness.value == 'REQUIRED'


def test_original_flattened_degree_does_not_swallow_independent_experience():
    row = source('tinix-a4b323db9579b030ea02274c')
    values = parts(row['text'])
    assert any(t == 'Có kinh nghiệm về lập trình' for t, _ in values)
    assert any(t == '(không có kinh nghiệm sẽ được đào tạo)' for t, _ in values)


def test_user_policy_experience_with_training_offer_is_preferred(engine):
    row = source('tinix-a4b323db9579b030ea02274c')
    result = engine.extract(text_document(row['text']), document_id=row['id'], input_context=row['input_context'])
    assert next(c for c in result.requirement_clauses
                if any(e.text == 'Có kinh nghiệm về lập trình' for e in c.evidence)).requiredness.value == 'PREFERRED'
    assert next(c for c in result.requirement_clauses
                if any(e.text.startswith('Tốt nghiệp') for e in c.evidence)).requiredness.value == 'REQUIRED'


def test_training_offer_preference_is_local_to_experience():
    text = 'Thành thạo SQL. Có kinh nghiệm Python (không có kinh nghiệm sẽ được đào tạo). Có khả năng đào tạo nhân viên.'
    values = parts(text)
    assert values[0][1] == 'REQUIRED'
    assert next(mode for t,mode in values if t == 'Có kinh nghiệm Python') == 'PREFERRED'
    assert values[-1][1] == 'REQUIRED'


def test_training_offer_does_not_activate_benefit_or_override_explicit_must():
    text = 'Bắt buộc có kinh nghiệm Python (không có kinh nghiệm sẽ được đào tạo)'
    assert parts(text)[0][1] == 'REQUIRED'
    text = 'Benefits\nCó kinh nghiệm Python (không có kinh nghiệm sẽ được đào tạo)'
    assert all(mode == 'INFORMATIONAL' for _,mode in parts(text))


@pytest.mark.parametrize('text', [
    'Experience with Snowflake - Cloud data warehouse platform',
    'Knowledge of Windows Server - Datacenter edition',
])
def test_single_descriptive_dash_is_not_an_independent_requirement(text):
    assert len(parts(text)) == 1


@pytest.mark.parametrize('identifier', [
    'tinix-a82854b13f64986bcb5d2d0b',
    'tinix-b4b96a08ba734a6db3bb4a09',
    'tinix-9bbcb7d2030a487e979b234b',
    'tinix-e9c69af4c4e5bc5db19a38d3',
    'tinix-0c8f0fa7e6538143edfbf5a3',
])
def test_non_offer_dash_does_not_create_new_metadata_or_scaffolding_criteria(engine, identifier):
    row = source(identifier)
    result = engine.extract(text_document(row['text']), document_id=row['id'], input_context=row['input_context'])
    active = [c for c in result.requirement_clauses if c.requiredness.value in ('REQUIRED','PREFERRED')]
    assert not any(c.expression.type.value == 'AMBIGUOUS' for c in active)
    assert not any(m.surface == 'là một lợi thế' and m.id in active_mentions(result) for m in result.mentions)
    assert result.requirement_atoms


@pytest.mark.parametrize('object_text', [
    'triển khai Docker', 'phát triển Python', 'quản trị Linux',
    'trong lĩnh vực phần mềm', 'Python', 'về SQL', 'với SQL', 'sử dụng SQL',
])
def test_whole_experience_advantage_does_not_depend_on_preposition(object_text):
    assert parts(f'Có kinh nghiệm {object_text} là một lợi thế.')[0][1] == 'PREFERRED'


@pytest.mark.parametrize('text', [
    'Bắt buộc Python, có kinh nghiệm với Docker là một lợi thế.',
    'Có kinh nghiệm với Python bắt buộc và Docker là một lợi thế.',
    'Có ít nhất 3 năm kinh nghiệm Python, ưu tiên 1 năm Docker.',
])
def test_preference_suffix_does_not_lower_explicit_mandatory_scope(text):
    assert parts(text)[0][1] == 'REQUIRED'


def test_original_employer_benefits_stop_without_losing_candidate_training(engine):
    row = source('it_job_posting-84779bd8c95379a8042a59eb')
    result = engine.extract(text_document(row['text']), document_id=row['id'], input_context=row['input_context'])
    active = active_mentions(result)
    stop = row['text'].index('Đãi ngộ và quyền lợi')
    assert not any(m.id in active and m.evidence.start >= stop for m in result.mentions)
    clause = next(c for c in result.requirement_clauses
                  if any(e.text == 'Có kinh nghiệm đào tạo nhân viên.' for e in c.evidence))
    assert clause.requiredness.value == 'PREFERRED'


@pytest.mark.parametrize('bullet', ['■', '•', '●', '▪', '✓'])
def test_heading_bullets_preserve_preference_and_benefit_scopes(bullet):
    text = f'{bullet} Requirements\nPython\n{bullet} Preferred\nSQL\n{bullet} Benefits\nAWS training'
    assert parts(text) == [('Python', 'REQUIRED'), ('SQL', 'PREFERRED'), ('AWS training', 'INFORMATIONAL')]


def test_source_candidate_mentoring_in_mobile_job_keeps_active_scope(engine):
    row = source('vietjobs-0c1dfa22aec5fe485b7c07a2')
    result = engine.extract(text_document(row['text']), document_id=row['id'], input_context=row['input_context'])
    active = active_mentions(result)
    assert any('đào tạo' in m.surface and m.id in active for m in result.mentions)


@pytest.mark.parametrize('text', [
    'Knowledge of SQL,\nPython and Docker',
    'Experience with Node.js and\n.NET',
    'Minimum 3 years of relevant\nexperience in Python',
    'Knowledge of Windows Server OS and Microsoft technologies for patch management,\n'
    'device management, backup, security',
])
def test_confirmed_wrapped_lists_and_phrases_stay_connected(text):
    assert len(parts(text)) == 1


def test_original_training_offer_not_candidate_mentoring(engine):
    row = source('vietjobs-709913c38cb0f8de1191e273')
    result = engine.extract(text_document(row['text']), document_id=row['id'], input_context=row['input_context'])
    active = active_mentions(result)
    assert not any(m.surface == 'đào tạo' and m.id in active for m in result.mentions)
    assert any('telesales' in m.surface.casefold() for m in result.mentions)
    assert any('không kinh nghiệm sẽ đào tạo' in r.details.get('evidence', {}).get('text', '')
               for r in result.review_items)


@pytest.mark.parametrize('text', [
    'Có khả năng đào tạo nhân viên.',
    'Có kinh nghiệm đào tạo đội ngũ kỹ thuật.',
    'Có khả năng mentoring nhân viên mới.',
])
def test_training_provider_competency_remains_required(engine, text):
    result = engine.extract(text_document(text), document_id='training-control', input_context='REQUIREMENTS')
    assert result.requirement_atoms
    assert any(c.requiredness.value == 'REQUIRED' for c in result.requirement_clauses)


def test_parenthetical_training_offer_preserves_other_skills(engine):
    text = 'Ưu tiên kinh nghiệm Python (không có kinh nghiệm sẽ được đào tạo). Có khả năng đào tạo nhân viên.'
    result = engine.extract(text_document(text), document_id='mixed-training', input_context='REQUIREMENTS')
    assert any(m.surface == 'Python' for m in result.mentions)
    assert any('đào tạo' in m.surface and m.evidence.start > text.index(').') for m in result.mentions)
    assert not any(m.surface == 'đào tạo' and m.evidence.start < text.index(').')
                   and m.id in active_mentions(result)
                   for m in result.mentions)

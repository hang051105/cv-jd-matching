"""Predicates keep their arguments; named objects keep their established types."""
import asyncio
from pathlib import Path

import pytest

from app.services.jd_extractor import JDExtractor
from app.services.jd_extractor.admission import admission
from app.services.jd_extractor.candidates import Candidate
from app.services.jd_extractor.structure import segment, requiredness
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document


@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json'))))


@pytest.mark.parametrize('surface', ['triển khai', 'nghiệm thu', 'thiết kế', 'designing', 'building', 'deploying', 'implement',
                                     'deploying services', 'triển khai hệ thống', 'building APIs'])
def test_action_predicate_is_not_an_unknown_technology(surface):
    text = 'Experience with ' + surface
    for reason in ('SOURCE_STRUCTURE', 'KNOWN_LIST', 'TYPED_SECTION'):
        candidate = Candidate(16, len(text), 'TECHNICAL_SKILL', None, 'UNRESOLVED', reason, 55)
        assert not admission(candidate, text)[0]


@pytest.mark.parametrize('surface', ['triển khai', 'nghiệm thu', 'designing', 'building'])
def test_even_explicit_patterns_cannot_type_a_bare_verb_as_technology(surface):
    candidate = Candidate(0, len(surface), 'TECHNICAL_SKILL', None, 'UNRESOLVED', 'RULE_PATTERN', 55)
    assert not admission(candidate, surface)[0]


def test_named_argument_does_not_turn_its_action_into_a_technology():
    text = 'deploying Docker'
    candidate = Candidate(0, len(text), 'TECHNICAL_SKILL', None, 'UNRESOLVED', 'SOURCE_STRUCTURE', 55)
    assert not admission(candidate, text, known_technical_ranges=[(10, 16)])[0]


@pytest.mark.parametrize('text,allowed', [
    ('3 years experience in analyzing data', True),
    ('3 năm kinh nghiệm trong phân tích dữ liệu', True),
    ('3 years ago; experience in deploying services', False),
    ('3 years experience in deploying', False),
])
def test_quantified_activity_keeps_its_object_without_borrowing_other_quantities(text, allowed):
    surface = text.rsplit(' in ', 1)[-1] if ' in ' in text else text.split(' trong ', 1)[-1]
    start = text.index(surface)
    candidate = Candidate(start, len(text), 'TECHNICAL_SKILL', None, 'UNRESOLVED', 'SOURCE_STRUCTURE', 55)
    assert admission(candidate, text)[0] == allowed


@pytest.mark.parametrize('text', [
    'Knowledge of designing, building and deploying systems.',
    'Có kiến thức thiết kế, triển khai và nghiệm thu hệ thống.',
])
def test_action_coordination_keeps_whole_requirement_without_fake_technologies(engine, text):
    result = engine.extract(text_document(text), document_id='predicate', input_context='REQUIREMENTS')
    assert not any(m.entity_type == 'TECHNICAL_SKILL' and not m.concept_id for m in result.mentions)
    assert any(m.entity_type == 'CAPABILITY' and 'systems' in m.surface.lower() or
               m.entity_type == 'CAPABILITY' and 'hệ thống' in m.surface for m in result.mentions)
    assert any(e.text == text for c in result.requirement_clauses for e in c.evidence)


@pytest.mark.parametrize('text', [
    'Có khả năng triển khai Docker và Kubernetes.',
    'Experience with deploying Docker and Kubernetes.',
    'Thành thạo Docker và Kubernetes.',
])
def test_action_does_not_consume_known_named_objects(engine, text):
    result = engine.extract(text_document(text), document_id='objects', input_context='REQUIREMENTS')
    assert {m.canonical_name for m in result.mentions if m.concept_id and m.entity_type == 'TECHNICAL_SKILL'} >= {'Docker', 'Kubernetes'}
    assert not any(m.entity_type == 'TECHNICAL_SKILL' and not m.concept_id for m in result.mentions)


def test_languages_products_and_equivalence_remain_typed(engine):
    text = 'Thành thạo Python, Java, Go, C++, C#, .NET và tiếng Anh.'
    result = engine.extract(text_document(text), document_id='identifiers', input_context='REQUIREMENTS')
    assert {m.surface for m in result.mentions if m.entity_type == 'TECHNICAL_SKILL' and m.concept_id} == {'Python', 'Java', 'Go', 'C++', 'C#', '.NET'}
    assert any(m.entity_type == 'LANGUAGE' and m.concept_id for m in result.mentions)
    result = engine.extract(text_document('Tools: React Query, SWR, or similar.'), document_id='new-names', input_context='REQUIREMENTS')
    assert {'React Query', 'SWR'} <= {m.surface for m in result.mentions}
    assert not any(m.surface.lower() == 'similar' for m in result.mentions)


def test_process_knowledge_does_not_turn_its_actions_into_technologies(engine):
    text = 'Am hiểu quy trình phát triển phần mềm, đặc biệt là quy trình kiểm thử, triển khai và nghiệm thu.'
    result = engine.extract(text_document(text), document_id='process', input_context='REQUIREMENTS')
    assert not any(m.entity_type == 'TECHNICAL_SKILL' and m.surface in {'triển khai', 'nghiệm thu'} for m in result.mentions)
    assert any(m.concept_id and 'quy trình' in m.surface for m in result.mentions)
    assert any(e.text == text for c in result.requirement_clauses for e in c.evidence)


def test_resolved_technical_phrase_is_not_rejected_as_an_unseen_action(engine):
    text = 'Có kinh nghiệm xử lý dữ liệu tập trung.'
    result = engine.extract(text_document(text), document_id='resolved-owner', input_context='REQUIREMENTS')
    assert any(m.canonical_name == 'Data Processing' and m.concept_id for m in result.mentions)
    assert not any(r.mandatory and r.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS') for r in result.review_items)


def test_knowledge_experience_and_ability_do_not_share_automatic_proof():
    from app.services.source_actions import action_frame
    from app.services.source_criteria import whole_predicate
    knowledge = action_frame('Knowledge of designing, building and deploying systems.', include_knowledge=True)
    assert knowledge.modality == 'KNOWLEDGE' and not knowledge.provable
    assert knowledge.actions == ('DESIGN', 'BUILD', 'DEPLOY') and knowledge.object_text == 'systems'
    assert whole_predicate('Knowledge of designing, building and deploying systems.') is None
    assert action_frame('Experience in designing and deploying systems.').modality == 'EXPERIENCE'
    assert not action_frame('Experience in designing and deploying systems.').provable
    assert action_frame('Ability to design and deploy systems.').provable
    assert not action_frame('Ability to design, deploy systems.').provable


def test_knowledge_owner_cannot_be_scored_as_execution_ability(engine):
    from app.services.source_criteria import atom_proof
    result = engine.extract(text_document('Knowledge of designing, building and deploying systems.'),
                            document_id='knowledge-modality', input_context='REQUIREMENTS')
    assert result.requirement_atoms
    assert all(atom_proof(result, atom) is None for atom in result.requirement_atoms)


@pytest.mark.parametrize('heading', ['Requirements and skills', 'Yêu cầu kinh nghiệm', 'Must- Have Skills', 'What you will bring'])
def test_explicit_heading_reopens_requirements_after_duties(heading):
    text = 'Responsibilities\nBuild software.\n' + heading + ':\nThành thạo Python.\nBenefits\nCompany trip.'
    rows = [(text[s.start:s.end], requiredness(text[s.start:s.end], s.section).value) for s in segment(text_document(text), input_context='AUTO')]
    assert next(level for value, level in rows if 'Thành thạo Python' in value) == 'REQUIRED'
    assert next(level for value, level in rows if 'Build software' in value) == 'RESPONSIBILITY'
    assert next(level for value, level in rows if 'Company trip' in value) == 'INFORMATIONAL'


def test_spaced_preference_heading_keeps_neighboring_required_sections():
    text = 'Requirements\nPython\nNice- to- Have Skills:\nDocker\nRequirements\nSQL\nBenefits\nAWS training'
    rows = {text[s.start:s.end]: requiredness(text[s.start:s.end], s.section).value
            for s in segment(text_document(text), input_context='AUTO')}
    assert rows['Python'] == rows['SQL'] == 'REQUIRED'
    assert rows['Docker'] == 'PREFERRED'
    assert rows['AWS training'] == 'INFORMATIONAL'


def test_professional_competencies_end_the_optional_tools_section():
    text = 'Requirements\nPython\nNice- to- Have Skills:\nDocker\nProfessional Competencies:\nGood communication skills.\nBenefits\nCompany trip.'
    rows = {text[s.start:s.end]: requiredness(text[s.start:s.end], s.section).value
            for s in segment(text_document(text), input_context='AUTO')}
    assert rows['Docker'] == 'PREFERRED'
    assert rows['Good communication skills.'] == 'REQUIRED'
    assert rows['Company trip.'] == 'INFORMATIONAL'

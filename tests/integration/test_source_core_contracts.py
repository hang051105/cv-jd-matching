"""Source frame, proof-carrying capabilities, and local quantity graph contracts."""
import asyncio
from pathlib import Path
from datetime import date
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from scripts.remaining_jd_audit import primary_gate

@pytest.fixture(scope='module')
def runtime():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

def jd(runtime,text):
 r=JDExtractor(runtime).extract(text_document(text),document_id='source-core',input_context='REQUIREMENTS')
 assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in r.mentions)
 return r

@pytest.mark.parametrize('text,comparator,value',[
 ('Three or more years of experience in Python.','GTE',3),
 ('Two or fewer years of experience in Python.','LTE',2),
 ('3 years Python and Java','GTE',3),
 ('3 years Python or Java','GTE',3),
])
def test_quantities_have_owned_constraints_not_number_entities(runtime,text,comparator,value):
 r=jd(runtime,text);assert primary_gate(r,text)=='PASS'
 assert {m.surface for m in r.mentions}<= {'Python','Java'}
 assert all(a.skill_duration and a.skill_duration.value==value and a.skill_duration.comparator==comparator for a in r.requirement_atoms)


def test_operator_inside_quantity_does_not_change_outer_and(runtime):
 text='2 years Python and 6 or more months Java'
 r=jd(runtime,text);assert primary_gate(r,text)=='PASS'
 assert r.requirement_clauses[0].expression.type=='ALL_OF'
 assert [(a.skill_duration.value,a.skill_duration.unit) for a in r.requirement_atoms]==[(2,'years'),(6,'months')]

@pytest.mark.parametrize('text',['3 years Python or AlienTool','Có khả năng phân tích yêu cầu phức tạp.',
 'Có kỹ năng giao tiếp tốt và AlienTool','At most 3 or more years Python'])
def test_source_proof_does_not_hide_unresolved_information(runtime,text):
 r=jd(runtime,text);assert primary_gate(r,text)!='PASS'

@pytest.mark.parametrize('text',['Kỹ năng giao tiếp tốt.','Kỹ năng làm việc theo nhóm tốt.',
 'Có kỹ năng phân tích yêu cầu.','Có kỹ năng phân tích yêu cầu, tư duy logic tốt.'])
def test_owners_explain_modifiers_without_invented_concepts(runtime,text):
 r=jd(runtime,text);assert primary_gate(r,text)=='PASS'
 assert not any(m.surface.casefold() in ('tốt','yêu cầu') for m in r.mentions)

@pytest.mark.parametrize('line,expected',[
 ('Analyzed requirements.','SATISFIED'),
 ('Analyzed business requirements.','SATISFIED'),
 ('Developed a service using Python.','MISSING'),
 ('Analyzed data.','MISSING'),
 ('No knowledge of requirements analysis.','MISSING'),
])
def test_capability_requires_action_and_object_not_tool_usage(runtime,line,expected):
 text='Có kỹ năng phân tích yêu cầu.'
 requirement=jd(runtime,text);assert primary_gate(requirement,text)=='PASS'
 cv=CVExtractor(runtime).extract(text_document('Projects\nService\n'+line),document_id='candidate-core')
 matched=MatchingEngine(runtime).match(requirement,cv,reference_date=date(2026,10,29))
 assert matched.requirement_matches[0].status==expected
 scored=ScoringEngine().score(matched,ScoringConfig(),config_version='source-core',jd_metadata=requirement)
 if expected=='SATISFIED':assert scored.required_score==100
 else:assert scored.required_score==0
 assert any('SOURCE_PREDICATE_OBJECT_V1' in a.warnings for a in matched.audit.values())


def test_proof_is_recomputed_when_category_or_object_is_edited(runtime):
 from app.services.source_criteria import atom_proof
 r=jd(runtime,'Có kỹ năng phân tích yêu cầu.')
 atom=r.requirement_atoms[0];assert atom_proof(r,atom)
 atom.category='experience';assert atom_proof(r,atom) is None


def test_closed_choice_keeps_different_local_thresholds(runtime):
 r=jd(runtime,'2 years Python or 3 years Java')
 assert r.requirement_clauses[0].expression.type=='ANY_OF'
 assert sorted(a.skill_duration.value for a in r.requirement_atoms)==[2,3]

@pytest.mark.parametrize('text,surface,canonical',[
 ('Có kinh nghiệm với cơ sở dữ liệu Oracle.','Oracle','Oracle Database'),
 ('Experience with databases: Oracle.','Oracle','Oracle Database'),
 ('Có kinh nghiệm trong AI/ML.','AI','Artificial Intelligence (AI)'),
])
def test_typed_local_domain_can_resolve_alias_without_fake_sibling(runtime,text,surface,canonical):
 r=jd(runtime,text)
 m=next(m for m in r.mentions if m.surface==surface)
 assert m.canonical_name==canonical and m.concept_id
 assert m.detection_metadata.get('source_domain_policy')=='TYPED_SOURCE_DOMAIN_V1'

@pytest.mark.parametrize('text,surface',[
 ('Possess ESB certifications from Oracle.','Oracle'),
 ('Experience with Adobe AI/ML.','AI'),
 ('Oracle is a company.','Oracle'),
])
def test_domain_proof_does_not_borrow_company_or_conflicting_context(runtime,text,surface):
 r=jd(runtime,text)
 assert not any(m.surface==surface and m.concept_id for m in r.mentions)


@pytest.mark.parametrize('line,score',[
 ('Phân tích yêu cầu',85),
 ('Không có kinh nghiệm phân tích yêu cầu',0),
 ('Did not analyze requirements',0),
])
def test_skills_capability_statement_preserves_assertion_without_becoming_usage(runtime,line,score):
 requirement=jd(runtime,'Có kỹ năng phân tích yêu cầu.')
 cv=CVExtractor(runtime).extract(text_document('Skills\n'+line),document_id='cv-stated')
 matched=MatchingEngine(runtime).match(requirement,cv,reference_date=date(2026,10,29))
 scored=ScoringEngine().score(matched,ScoringConfig(),config_version='capability-stated',jd_metadata=requirement)
 assert scored.required_score==score
 assert all(m.assertion!='USED' for m in cv.mentions if m.entity_type=='CAPABILITY')


@pytest.mark.parametrize('text',[
 '3 years of experience analyzing requirements.',
 '3 years Tools: NebulaProbe.',
])
def test_source_reference_cannot_discard_duration(runtime,text):
 from app.services.source_criteria import atom_proof as predicate_proof
 from app.services.source_names import atom_proof as name_proof
 r=jd(runtime,text)
 assert primary_gate(r,text)!='PASS'
 assert all(not predicate_proof(r,a) and not name_proof(r,a) for a in r.requirement_atoms)


def test_complete_known_soft_skill_survives_predicate_discovery(runtime):
 r=jd(runtime,'Có khả năng giải quyết vấn đề tốt.')
 assert any(m.concept_id and m.surface=='giải quyết vấn đề tốt' for m in r.mentions)
 assert not any('SOURCE_PREDICATE' in m.detection_reasons for m in r.mentions)


@pytest.mark.parametrize('text,known_surface',[
 ('Kỹ năng phân tích yêu cầu.','Kỹ năng phân tích'),
])
def test_known_predicate_arguments_keep_identity_without_duplicate_score(runtime,text,known_surface):
 r=jd(runtime,text)
 argument=next(m for m in r.mentions if m.surface==known_surface and m.concept_id)
 assert 'CAPABILITY_ARGUMENT' in argument.detection_reasons
 assert len(r.requirement_atoms)==1
 assert argument.id not in r.requirement_atoms[0].mention_ids
 assert primary_gate(r,text)=='PASS'


@pytest.mark.parametrize('text,surface',[
 ('Tối thiểu 3 năm kinh nghiệm trong phân tích dữ liệu.','phân tích dữ liệu'),
 ('At least 3 years experience with programming languages such as Python, Java.','programming languages'),
])
def test_new_source_owners_do_not_erase_existing_duration_binding(runtime,text,surface):
 r=jd(runtime,text)
 owner=next(m for m in r.mentions if m.surface==surface)
 assert any(owner.id in a.mention_ids and a.skill_duration and a.skill_duration.value==3 for a in r.requirement_atoms)
 assert not any('SOURCE_PREDICATE' in m.detection_reasons for m in r.mentions)


@pytest.mark.parametrize('requirement,positive,negative',[
 ('Ability to write unit tests.','Wrote unit tests.','Developed a service using Python.'),
 ('Ability to analyze data.','Analyzed data.','Analyzed requirements.'),
 ('Ability to analyze business requirements.','Analyzed business requirements.','Analyzed data.'),
])
def test_action_matrix_requires_correct_local_action_object(runtime,requirement,positive,negative):
 target=jd(runtime,requirement)
 assert primary_gate(target,requirement)=='PASS'
 for line,score in ((positive,100),(negative,0)):
  cv=CVExtractor(runtime).extract(text_document('Projects\nService\n'+line),document_id='matrix-cv')
  matched=MatchingEngine(runtime).match(target,cv,reference_date=date(2026,10,29))
  scored=ScoringEngine().score(matched,ScoringConfig(),config_version='source-matrix',jd_metadata=target)
  assert scored.required_score==score
  if score:assert matched.requirement_matches[0].candidate_fact_ids


@pytest.mark.parametrize('cvtext,soft_score', [
    ('Skills\nJava', 0),
    ('Skills\nJava\nKỹ năng giao tiếp', 1),
])
def test_flattened_choice_and_independent_soft_skill_keep_separate_scores(runtime, cvtext, soft_score):
    from decimal import Decimal
    text = 'Có kinh nghiệm Python hoặc Java, Có kỹ năng giao tiếp tốt.'
    requirement = jd(runtime, text)
    assert primary_gate(requirement, text) == 'PASS'
    cv = CVExtractor(runtime).extract(text_document(cvtext), document_id='flattened-cv')
    matched = MatchingEngine(runtime).match(requirement, cv, reference_date=date(2026, 10, 30))
    scored = ScoringEngine().score(matched, ScoringConfig(), config_version='dev-boundaries', jd_metadata=requirement)
    by_category = {unit.category.value: unit for unit in scored.requirement_scores}
    assert by_category['technical'].score == Decimal('0.85')
    assert by_category['technical'].inputs['expression_type'] == 'ANY_OF'
    assert by_category['soft_skill'].score == soft_score
    expected = 100 * (Decimal('.35') * Decimal('.85') + Decimal('.10') * soft_score) / Decimal('.45')
    assert scored.final_score == pytest.approx(expected)
    assert len(scored.requirement_scores) == 2


@pytest.mark.parametrize('source,canonical', [
    ('Viết unit test.', 'Unit Testing'),
    ('Ability to write unit tests.', 'Unit Testing'),
    ('Có khả năng xây dựng API với Python.', 'Python'),
    ('Có khả năng sử dụng Docker.', 'Docker'),
])
def test_technical_objects_are_scored_without_an_action_wrapper(runtime,source,canonical):
    r=jd(runtime,source)
    owners={mid for atom in r.requirement_atoms for mid in atom.mention_ids}
    assert any(m.id in owners and m.entity_type=='TECHNICAL_SKILL' and m.canonical_name==canonical for m in r.mentions)
    assert not any(m.id in owners and m.entity_type=='CAPABILITY' for m in r.mentions)
    assert all(source[m.evidence.start:m.evidence.end]==m.surface for m in r.mentions)
    assert primary_gate(r,source)=='PASS'


def test_unit_testing_in_cv_skills_does_not_add_a_duplicate_predicate(runtime):
    cv=CVExtractor(runtime).extract(text_document('Skills\nAbility to write unit tests.'),document_id='technical-object-cv')
    assert any(m.canonical_name=='Unit Testing' for m in cv.mentions)
    assert not any('CV_SOURCE_PREDICATE' in m.detection_reasons for m in cv.mentions)


@pytest.mark.parametrize('name',['Obj-C','Nebula-C','Quantum-Python'])
def test_unknown_hyphenated_name_never_becomes_its_known_suffix(runtime,name):
    source='Có kiến thức Swift/'+name+'.'
    r=jd(runtime,source)
    suffix=name.split('-')[-1]
    assert not any(m.surface==suffix and m.concept_id for m in r.mentions)
    assert any(m.surface==name for m in r.mentions)
    cv=CVExtractor(runtime).extract(text_document('Skills\n'+name),document_id='hyphen-name')
    assert not any(m.surface==suffix and m.concept_id for m in cv.mentions)
    assert any(m.surface==name for m in cv.mentions)


def test_hyphen_guard_keeps_standalone_and_slash_alternative_names(runtime):
    r=jd(runtime,'Có kiến thức Swift/C, C++ và C#.')
    assert {'Swift','C','C++','C#'} <= {m.surface for m in r.mentions if m.concept_id}



def test_hyphen_guard_preserves_known_multiword_modifier_phrases(runtime):
    source='Experience handling cross-browser compatibility issues.'
    r=jd(runtime,source)
    assert any(m.surface=='browser compatibility' and m.concept_id for m in r.mentions)
    cv=CVExtractor(runtime).extract(text_document('Skills\ncross-browser compatibility'),document_id='hyphen-modifier')
    assert any(m.surface=='browser compatibility' and m.concept_id for m in cv.mentions)

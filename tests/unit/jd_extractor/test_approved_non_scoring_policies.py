"""Human-approved generic IT knowledge and company-compliance policies."""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor

@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.7.json'))))

@pytest.mark.parametrize('text,policy',[
    ('Kiến thức cơ bản về công nghệ thông tin (IT).','GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1'),
    ('Có nền tảng kiến thức về công nghệ thông tin.','GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1'),
    ('Kiến thức nền tảng tốt về CNTT.','GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1'),
    ('Basic knowledge of information technology.','GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1'),
    ('General understanding of IT.','GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1'),
    ('Tuyệt đối tuân thủ chính sách bảo mật công nghệ thông tin của công ty.','COMPANY_COMPLIANCE_NOT_SCORED_V1'),
    ('Tuân thủ các quy định của công ty.','COMPANY_COMPLIANCE_NOT_SCORED_V1'),
    ('Must comply with company security policies.','COMPANY_COMPLIANCE_NOT_SCORED_V1'),
])
def test_general_phrase_is_preserved_without_scoring_or_mandatory_review(engine,text,policy):
    r=engine.extract(text_document(text),document_id='non-scoring',input_context='REQUIREMENTS')
    assert not r.requirement_atoms
    items=[i for i in r.review_items if i.details and i.details.get('policy')==policy]
    assert items and all(not i.mandatory for i in items)
    for i in items:
        e=i.details['evidence'];assert text[e['start']:e['end']]==e['text']
    # Publication confirmation is the existing workflow guard, separate from
    # an unresolved requirement. Human policies do not auto-publish a JD.
    assert not any(i.mandatory and not i.message.startswith('RECRUITER_CONFIRMATION_REQUIRED:') for i in r.review_items)

@pytest.mark.parametrize('text',[
    'Kiến thức cơ bản về CNTT và thành thạo SQL; ít nhất 2 năm Python.',
    'General knowledge of IT and proficient SQL; at least 2 years Python.',
    'Tuân thủ chính sách của công ty và thành thạo SQL; ít nhất 2 năm Python.',
])
def test_concrete_skills_and_duration_survive_policy_in_same_source(engine,text):
    r=engine.extract(text_document(text),document_id='mixed-policy',input_context='REQUIREMENTS')
    sql=next(m for m in r.mentions if m.surface=='SQL')
    python=next(m for m in r.mentions if m.surface=='Python')
    assert any(sql.id in a.mention_ids for a in r.requirement_atoms)
    atoms=[a for a in r.requirement_atoms if python.id in a.mention_ids and a.skill_duration]
    assert atoms and atoms[0].skill_duration.value==2

@pytest.mark.parametrize('text',[
    'Knowledge of IT security.',
    'Kiến thức về bảo mật mạng và ISO 27001.',
    'Tốt nghiệp Đại học chuyên ngành công nghệ thông tin.',
])
def test_concrete_or_qualified_requirement_is_not_generic_policy(engine,text):
    r=engine.extract(text_document(text),document_id='specific-policy',input_context='REQUIREMENTS')
    assert not any(i.details and i.details.get('policy') in ('GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1','COMPANY_COMPLIANCE_NOT_SCORED_V1') for i in r.review_items)
    assert r.requirement_atoms

def test_policy_does_not_erase_a_duration_bound_to_general_knowledge():
    from app.services.jd_extractor.non_scoring_policy import regions
    assert not regions('2 năm kiến thức cơ bản về CNTT.',[])

@pytest.mark.parametrize('text',['Basic knowledge of it.','General understanding of It.'])
def test_english_pronoun_is_not_information_technology(text):
    from app.services.jd_extractor.non_scoring_policy import regions
    assert not regions(text,[])

def test_business_system_domains_are_industries_not_education_majors(engine):
    text='Có kinh nghiệm làm việc với các hệ thống nghiệp vụ lớn (bảo hiểm, tài chính, ngân hàng).'
    r=engine.extract(text_document(text),document_id='business-system',input_context='REQUIREMENTS')
    rows=[m for m in r.mentions if m.surface=='tài chính']
    assert rows and all(m.entity_type=='INDUSTRY' and m.concept_id for m in rows)

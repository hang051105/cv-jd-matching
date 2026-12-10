"""Education and employment-domain frames choose types, never taxonomy order."""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor

@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.6.json'))))

@pytest.mark.parametrize('text,surface',[
    ('Ưu tiên ứng viên có kinh nghiệm tại doanh nghiệp tài chính, ngân hàng.', 'tài chính'),
    ('Ưu tiên ứng viên có kinh nghiệm tại doanh nghiệp tài chính, ngân hàng.', 'ngân hàng'),
    ('Ít nhất 6 tháng kinh nghiệm làm ngân hàng.', 'ngân hàng'),
    ('Ưu tiên ứng viên từng làm trong các dự án ngân hàng.', 'ngân hàng'),
])
def test_employment_domain_is_not_education_major(engine,text,surface):
    r=engine.extract(text_document(text),document_id='domain',input_context='REQUIREMENTS')
    rows=[m for m in r.mentions if m.surface==surface]
    assert rows and all(m.entity_type=='INDUSTRY' and m.concept_id for m in rows)
    assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in rows)

@pytest.mark.parametrize('text',[
    'Tốt nghiệp Đại học chuyên ngành ngân hàng.',
    'Tốt nghiệp Đại học chuyên ngành tài chính.',
])
def test_education_frame_still_keeps_major(engine,text):
    r=engine.extract(text_document(text),document_id='major',input_context='REQUIREMENTS')
    assert any(m.entity_type=='MAJOR' and m.concept_id for m in r.mentions)
    assert not any(m.entity_type=='INDUSTRY' for m in r.mentions)

def test_domain_knowledge_is_preserved_but_not_scored_per_user_policy(engine):
    text='Kiến thức cơ bản về ngân hàng.'
    r=engine.extract(text_document(text),document_id='knowledge',input_context='REQUIREMENTS')
    assert not r.requirement_atoms
    assert any(i.details and i.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1'
               and i.details['evidence']['text']==text.rstrip('.') for i in r.review_items)

def test_generic_technical_knowledge_uses_separate_human_approved_policy(engine):
    text='Kiến thức cơ bản về công nghệ thông tin.'
    r=engine.extract(text_document(text),document_id='technical-knowledge',input_context='REQUIREMENTS')
    assert not any(i.details and i.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' for i in r.review_items)
    assert not r.requirement_atoms
    assert any(i.details and i.details.get('policy')=='GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1' for i in r.review_items)

import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor

@pytest.fixture(scope='module')
def runtime():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

@pytest.mark.parametrize('tail',['hoặc các chuyên ngành liên quan khác','hoặc ngành liên quan','or other related fields'])
def test_related_field_tail_is_a_scoped_modifier_not_unknown_major(runtime,tail):
 text='Tốt nghiệp đại học chuyên ngành công nghệ thông tin, toán học '+tail+'.'
 j=JDExtractor(runtime).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert all(m.concept_id for m in j.mentions)
 assert {m.canonical_name for m in j.mentions if m.entity_type=='MAJOR'}=={'Công nghệ thông tin','Toán học'}
 assert j.requirement_clauses[0].expression.type=='ALL_OF'
 assert j.requirement_clauses[0].expression.children[1].type=='OPEN_ANY_OF'
 assert j.requirement_clauses[0].evidence[0].text==text

def test_company_environment_is_source_metadata_without_erasing_industry(runtime):
 text='Ưu tiên từng làm trong môi trường Startup trong các lĩnh vực: Y tế, giáo dục, FMCG.'
 j=JDExtractor(runtime).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert not any(m.surface=='Startup' for m in j.mentions)
 assert any(m.entity_type=='INDUSTRY' for m in j.mentions)
 assert any(r.details.get('policy')=='COMPANY_ENVIRONMENT_NOT_SCORED_V1' and r.resolved for r in j.review_items)

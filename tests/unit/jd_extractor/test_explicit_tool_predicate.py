"""Explicit typed tool arguments own scoring; task source is retained."""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor

@pytest.fixture(scope='module')
def runtime():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.10.json')))

@pytest.mark.parametrize('text',[
 'Có khả năng code cơ bản với các ngôn ngữ query như SQL, hoặc Python để xử lý mô hình dự báo.',
 'Có khả năng lập trình với các ngôn ngữ như Python hoặc Java để xử lý dữ liệu.',
 'Ability to code with programming languages such as Python or Java for data analysis.',
])
def test_typed_named_languages_do_not_become_prose_capabilities(runtime,text):
 j=JDExtractor(runtime).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 expected={'SQL','Python'} if 'SQL' in text else {'Python','Java'}
 assert {m.canonical_name for m in j.mentions if m.entity_type=='TECHNICAL_SKILL'}==expected
 assert not any(m.entity_type=='CAPABILITY' for m in j.mentions)
 assert len(j.requirement_atoms)==2 and j.requirement_clauses[0].expression.type=='ANY_OF'
 assert j.requirement_clauses[0].evidence[0].text==text

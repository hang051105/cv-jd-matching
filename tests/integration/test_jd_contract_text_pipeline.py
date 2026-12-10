"""Local production text parser -> extraction -> structural comparison, no DB/model."""
import asyncio
from pathlib import Path
import pytest
from app.services.document_parser.text_parser import parse_text
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.jd_extraction_delta import compare

@pytest.fixture(scope='module')
def runtime():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.0.json'))))

def test_canonical_evidence_and_named_arguments(runtime):
    parsed=parse_text('Yêu cầu\r\nCó khả năng thiết kế web đẹp mắt, chuẩn UX/UI, hiểu biết cơ bản về HTML/CSS là một lợi thế.')
    result=runtime.extract(parsed.document,document_id='integration')
    assert {'HTML','CSS','UX/UI'} <= {m.surface for m in result.mentions}
    for m in result.mentions:
        assert parsed.document.canonical_text[m.evidence.start:m.evidence.end]==m.surface
    assert any(c.requiredness=='PREFERRED' and 'HTML/CSS' in c.evidence[0].text for c in result.requirement_clauses)
    assert not any(row['removed'] or row['added'] for row in compare(result.model_dump(mode='json'),result.model_dump(mode='json')).values())

def test_unknown_name_and_unclassified_prose_remain_distinct(runtime):
    parsed=parse_text('Yêu cầu\nThành thạo Python, SomeNewFramework và Docker.\nKhả năng học hỏi nhanh.')
    result=runtime.extract(parsed.document,document_id='integration')
    assert any(m.surface=='SomeNewFramework' and m.concept_id is None for m in result.mentions)
    assert not any(m.surface=='học hỏi nhanh' and m.entity_type=='TECHNICAL_SKILL' for m in result.mentions)
    assert any(r.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS:') for r in result.review_items)

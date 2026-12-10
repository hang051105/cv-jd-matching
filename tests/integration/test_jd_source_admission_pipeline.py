"""TEXT -> JD -> validation -> CV matching/scoring, offline and without DB."""
import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path
import pytest
from app.services.document_parser.text_parser import parse_text
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from scripts.remaining_jd_audit import primary_gate

@pytest.fixture(scope='module')
def taxonomy():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

@pytest.mark.parametrize('skills,expected',[('Python, SQL','SATISFIED'),('Python','MISSING')])
def test_usage_objects_are_scored_once_and_missing_cv_evidence_is_not_jd_review(taxonomy,skills,expected):
    parsed=parse_text('Yêu cầu\r\nCó khả năng làm việc với Python và SQL.')
    jd=JDExtractor(taxonomy).extract(parsed.document,document_id='jd-use')
    assert len(jd.requirement_atoms)==2
    assert primary_gate(jd,parsed.document.canonical_text)=='PASS'
    cv=CVExtractor(taxonomy).extract(text_document('Skills\n'+skills),document_id='cv-use')
    matched=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,28))
    group=next(m for m in matched.requirement_matches if m.children)
    assert group.status==expected
    scored=ScoringEngine().score(matched,ScoringConfig(),config_version='source-admission',jd_metadata=jd)
    if expected=='SATISFIED':assert scored.final_score==Decimal('85')
    else:assert scored.final_score<Decimal('85')
    assert primary_gate(jd,parsed.document.canonical_text)=='PASS'

def test_unknown_tool_retains_custom_review_instead_of_unearned_readiness(taxonomy):
    text='Thành thạo Python và SomeNewFramework.'
    jd=JDExtractor(taxonomy).extract(text_document(text),document_id='unknown-use',input_context='REQUIREMENTS')
    assert any(m.surface=='SomeNewFramework' and not m.concept_id for m in jd.mentions)
    assert primary_gate(jd,text)=='CUSTOM_REVIEW_REQUIRED'

def test_degree_of_is_valid_without_erasing_major(taxonomy):
    text='Degree : Bachelor’s degree of Information Technology or equivalent.'
    jd=JDExtractor(taxonomy).extract(text_document(text),document_id='degree-of',input_context='REQUIREMENTS')
    assert primary_gate(jd,text)=='PASS'
    assert {'DEGREE','MAJOR'}=={m.entity_type for m in jd.mentions}

"""Source clause from the development corpus; CVs here are synthetic controls."""
import asyncio
from pathlib import Path
from datetime import date
from decimal import Decimal
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.jobs.review_validation import validate_scoring_requirements
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig

SOURCE=('Kinh nghiệm thực tế với ít nhất 2 trong số: NLP/LLM (Transformers, RAG, Fine tuning), '
        'Computer Vision (Object Detection, OCR), Recommendation Systems, Time Series Forecasting')

@pytest.fixture(scope='module')
def runtime_taxonomy():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.3.json')))


def test_development_count_source_retains_four_fields_and_unmapped_examples(runtime_taxonomy):
    jd=JDExtractor(runtime_taxonomy).extract(text_document(SOURCE),document_id='field-source',input_context='REQUIREMENTS')
    assert jd.requirement_tree.type=='AT_LEAST_N' and len(jd.requirement_tree.children)==4
    assert jd.requirement_tree.min_count==2
    unknown=next(m for m in jd.mentions if m.surface=='Fine tuning')
    assert unknown.concept_id is None and 'COUNTED_FIELD_EXAMPLE' in unknown.detection_reasons
    assert not any(unknown.id in a.mention_ids for a in jd.requirement_atoms)
    assert any(m.surface=='OCR' and m.canonical_name=='Optical Character Recognition (OCR)' for m in jd.mentions)
    assert any(m.surface=='Recommendation Systems' and m.canonical_name=='Recommender Systems' for m in jd.mentions)
    validate_scoring_requirements(jd)


@pytest.mark.parametrize('description,expected',[
    ('Used RAG with LLMs for text generation.',Decimal('.5')),
    ('Used RAG with LLMs for text generation and OCR for image recognition.',Decimal('1')),
])
def test_raw_cv_usage_proves_one_or_two_fields(runtime_taxonomy,description,expected):
    jd=JDExtractor(runtime_taxonomy).extract(text_document(SOURCE),document_id='field-source',input_context='REQUIREMENTS')
    text='Experience\nSoftware Engineer at Example\n01/2020 - 01/2025\n'+description
    cv=CVExtractor(runtime_taxonomy).extract(text_document(text),document_id='cv')
    matched=MatchingEngine(runtime_taxonomy).match(jd,cv,reference_date=date(2026,10,27))
    scored=ScoringEngine().score(matched,ScoringConfig(),config_version='approved-field-policy',jd_metadata=jd)
    assert scored.requirement_scores[0].score==expected

"""Production text parsing through source validation, matching, scoring and explanation."""
import asyncio
from pathlib import Path
from datetime import date
from decimal import Decimal
import pytest
from app.services.document_parser.text_parser import parse_text
from scripts.benchmark_extraction import taxonomy_from
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.explanation.explanation_service import ExplanationService
from app.services.jobs.review_validation import validate_interpretation,validate_scoring_requirements
from app.domain.scoring import ScoringConfig

@pytest.fixture(scope='module')
def runtime():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.10.json')))

def test_shared_software_class_source_passes_structural_scoring_gate_without_fake_recruiter_approval(runtime):
    text='Yêu cầu\r\nCó khả năng sử dụng các công cụ, phần mềm phân tích dữ liệu hoặc về tài chính.'
    parsed=parse_text(text).document
    cvdoc=parse_text('Skills\r\nPandas').document
    jd=JDExtractor(runtime).extract(parsed,document_id='software-source')
    cv=CVExtractor(runtime).extract(cvdoc,document_id='software-cv')
    validate_interpretation(jd,'software-source',parsed.canonical_text)
    validate_scoring_requirements(jd)
    assert jd.requirement_clauses[0].expression.type=='ANY_OF'
    assert any(i.message.startswith('RECRUITER_CONFIRMATION_REQUIRED:') and not i.resolved for i in jd.review_items)
    assert not any(a.reviewed_by or a.reviewed_at for a in jd.requirement_atoms)
    for m in jd.mentions:assert parsed.canonical_text[m.evidence.start:m.evidence.end]==m.surface
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    score=ScoringEngine().score(matched,ScoringConfig(),config_version='software-integration',jd_metadata=jd)
    assert score.final_score==Decimal('85')
    explained=ExplanationService().explain(matched,score,jd=jd,cv=cv)
    assert any(r.template_key=='SOFTWARE_CLASS_MEMBERSHIP' for r in explained.requirement_explanations)
    for ref in explained.evidence:assert cvdoc.canonical_text[ref.evidence.start:ref.evidence.end]==ref.evidence.text

def test_generic_software_purpose_keeps_raw_cv_and_professional_duration(runtime):
    jd=JDExtractor(runtime).extract(parse_text('Requirements\n2 years using data analysis software.').document,document_id='software-years')
    doc=parse_text('Experience\nEngineer at A\n01/2020 - 12/2021\nUsed software to analyze sales data.').document
    cv=CVExtractor(runtime).extract(doc,document_id='software-used')
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    score=ScoringEngine().score(matched,ScoringConfig(),config_version='software-duration-integration',jd_metadata=jd)
    assert score.requirement_scores[0].score==1
    assert score.requirement_scores[0].inputs['skill_duration_months']=='24'
    assert not any(m.canonical_name in ('Power BI','Tableau') for m in cv.mentions)
    explained=ExplanationService().explain(matched,score,jd=jd,cv=cv)
    assert explained.requirement_explanations[0].template_key=='SOFTWARE_PURPOSE_SOURCE'

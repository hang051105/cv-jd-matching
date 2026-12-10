"""Human-approved 2026-10-28: max branches, one fixed experience unit."""
import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.jobs.review_validation import validate_scoring_requirements
from app.services.explanation.explanation_service import ExplanationService
from app.domain.scoring import ScoringConfig

@pytest.fixture(scope='module')
def taxonomy():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

@pytest.mark.parametrize('text',[
 'Đại học hoặc 5 năm kinh nghiệm làm việc.',
 'Bachelor degree or 5 years of experience.',
 'Bachelor degree in Computer Science or 5 years of experience.',
])
@pytest.mark.parametrize('cvtext,expected',[
 ('Education\nGraduated with Bachelor degree in Computer Science','100'),
 ('Experience\nEngineer at Example\n01/2020 - 12/2024','100'),
 ('Experience\nEngineer at Example\n01/2020 - 12/2022','60'),
 ('Education\nGraduated with Bachelor degree in Computer Science\nExperience\nEngineer at Example\n01/2020 - 12/2024','100'),
 ('Education\nBachelor degree in Computer Science\nExperience\nEngineer at Example\n01/2020 - 12/2024','100'),
 ('Skills\nPython','0'),
])
def test_qualification_choice_is_one_fixed_category_unit(taxonomy,text,cvtext,expected):
 jd=JDExtractor(taxonomy).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 validate_scoring_requirements(jd)
 cv=CVExtractor(taxonomy).extract(text_document(cvtext),document_id='cv')
 m=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,28))
 s=ScoringEngine().score(m,ScoringConfig(),config_version='approved-qualification-choice',jd_metadata=jd)
 assert len(s.requirement_scores)==1 and s.final_score==Decimal(expected)
 assert s.requirement_scores[0].category=='experience'
 assert s.requirement_scores[0].inputs['qualification_choice_policy']=='DEGREE_OR_DURATION_MAX_EXPERIENCE_V1'
 assert [c.category for c in s.category_scores if c.active]==['experience']
 ExplanationService().explain(m,s,jd=jd,cv=cv)
 from app.services.processing.engine_pipeline import resolve_runtime_scores
 resolved=resolve_runtime_scores(s)
 assert resolved.final_score==Decimal(expected)
 assert [c.category for c in resolved.category_scores if c.active]==['experience']
 ExplanationService().explain(m,resolved,jd=jd,cv=cv)

@pytest.mark.parametrize('cvtext,expected',[('Skills\nPython','0'),('Experience\nEngineer at Example\n01/2020 - 12/2020','100')])
def test_unquantified_equivalence_uses_approved_presence_policy(taxonomy,cvtext,expected):
 jd=JDExtractor(taxonomy).extract(text_document('University degree or equivalent experience.'),document_id='jd',input_context='REQUIREMENTS')
 validate_scoring_requirements(jd)
 cv=CVExtractor(taxonomy).extract(text_document(cvtext),document_id='cv')
 m=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,28))
 s=ScoringEngine().score(m,ScoringConfig(),config_version='approved-presence',jd_metadata=jd)
 assert s.final_score==Decimal(expected)
 ExplanationService().explain(m,s,jd=jd,cv=cv)

def test_degree_and_experience_remain_two_required_groups(taxonomy):
 jd=JDExtractor(taxonomy).extract(text_document('Bachelor degree. 5 years of experience.'),document_id='jd',input_context='REQUIREMENTS')
 assert len(jd.requirement_clauses)==2
 assert all(c.expression.type=='ATOM' for c in jd.requirement_clauses)

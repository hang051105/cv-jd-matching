"""Education syntax on repository release, including a major-only CV control."""
import asyncio
from datetime import date
from tests.campaign_fixtures import CURRENT_TAXONOMY
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.jobs.review_validation import validate_scoring_requirements
from app.services.matching import MatchingEngine
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from tests.unit.matching.conftest import cv_of,mention

@pytest.fixture(scope='module')
def candidate():
 return asyncio.run(taxonomy_from(CURRENT_TAXONOMY))

@pytest.mark.parametrize('text',[
 'Bachelor’s degree or up majoring in Computer Science/Information Technology or equivalent',
 'Bachelor degree or higher with Information Technology major',
])
def test_degree_higher_and_major_are_separate_requirements(candidate,text):
 jd=JDExtractor(candidate).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert jd.requirement_clauses[0].expression.type=='ALL_OF'
 validate_scoring_requirements(jd)
 majors=[m for m in jd.mentions if m.entity_type=='MAJOR' and m.concept_id]
 assert majors
 cv=cv_of(mention(majors[0].surface,kind='MAJOR',assertion='STATED',concept=majors[0].concept_id)).model_copy(update={'taxonomy_version':candidate.version})
 result=MatchingEngine(candidate).match(jd,cv,reference_date=date(2026,10,23))
 assert result.requirement_matches[0].status!='SATISFIED'

def test_final_year_student_alternative_is_not_silently_discarded(candidate):
 text='Bachelor’s degree (or final-year student) in Information Technology or a related field.'
 jd=JDExtractor(candidate).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert any(r.mandatory for r in jd.review_items)
 assert any('student' in e.text for a in jd.requirement_atoms for e in a.evidence)

@pytest.mark.parametrize('degree', ['Bachelor’s degree','Bachelor&039;s degree'])
def test_unquantified_equivalent_experience_alternative_uses_approved_presence(candidate,degree):
 text=f'{degree} in Computer Science, Information Technology, or a related field (or equivalent experience).'
 jd=JDExtractor(candidate).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert jd.requirement_clauses[0].expression.type=='ANY_OF'
 assert any(a.category=='experience' and a.resolution_status=='RESOLVED' and a.unsupported_scope is None for a in jd.requirement_atoms)
 assert any(r.resolved and r.details.get('policy')=='POSITIVE_PROFESSIONAL_EXPERIENCE_V1' for r in jd.review_items)
 validate_scoring_requirements(jd)

def test_equivalent_major_does_not_create_experience_alternative(candidate):
 jd=JDExtractor(candidate).extract(text_document('Bachelor’s degree in Information Technology or equivalent.'),document_id='jd',input_context='REQUIREMENTS')
 assert not any(a.unsupported_scope=='DEGREE_EXPERIENCE_ALTERNATIVE_REQUIRES_POLICY' for a in jd.requirement_atoms)

def test_vietnamese_equivalent_experience_uses_approved_presence_policy(candidate):
 jd=JDExtractor(candidate).extract(text_document('Đại học hoặc kinh nghiệm tương đương.'),document_id='jd',input_context='REQUIREMENTS')
 assert jd.requirement_clauses[0].expression.type=='ANY_OF'
 assert any(r.resolved and r.details.get('policy')=='POSITIVE_PROFESSIONAL_EXPERIENCE_V1' for r in jd.review_items)

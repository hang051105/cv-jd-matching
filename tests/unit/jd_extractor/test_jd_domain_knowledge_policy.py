"""Ignored knowledge scopes never remove adjacent skills or industry employment."""
from datetime import date
import pytest
from app.domain.scoring import ScoringConfig
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.jobs.review_validation import validate_positive_scoring_scope
from app.core.exceptions import WorkflowError
from scripts.evaluation_integrity import text_document
from tests.unit.jd_extractor.test_full_it_industry_knowledge import taxonomy_full11

@pytest.mark.parametrize('text',['Am hiểu nghiệp vụ ngân hàng','Knowledge of insurance industry','Hiểu biết về lĩnh vực ngân hàng'])
def test_ignored_knowledge_alone_has_no_positive_scoring_criterion(taxonomy_full11,text):
 jd=JDExtractor(taxonomy_full11).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert not jd.requirement_atoms
 with pytest.raises(WorkflowError) as error:validate_positive_scoring_scope(jd,ScoringConfig())
 assert error.value.code=='NO_POSITIVE_SCORING_CRITERIA'
 assert any(r.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' for r in jd.review_items)

@pytest.mark.parametrize('text',[
 'Knowledge of banking industry and Python required.',
 'Am hiểu lĩnh vực ngân hàng và Python',
 'Python required and knowledge of insurance industry.',
])
def test_adjacent_python_scores_as_the_same_plain_skill(taxonomy_full11,text):
 cv=CVExtractor(taxonomy_full11).extract(text_document('Skills\nPython'),document_id='cv')
 scores=[]
 for source in ['Python required.',text]:
  jd=JDExtractor(taxonomy_full11).extract(text_document(source),document_id='jd',input_context='REQUIREMENTS')
  validate_positive_scoring_scope(jd,ScoringConfig())
  assert len(jd.requirement_atoms)==1
  matched=MatchingEngine(taxonomy_full11).match(jd,cv,reference_date=date(2026,10,23))
  scores.append(ScoringEngine().score(matched,ScoringConfig(),config_version='r5-policy',jd_metadata=jd).final_score)
 assert scores[0]==scores[1]==85

def test_industry_employment_duration_is_retained(taxonomy_full11):
 text='At least 2 years experience in insurance industry.'
 jd=JDExtractor(taxonomy_full11).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert not any(r.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' for r in jd.review_items)
 assert any(a.experience_constraint for a in jd.requirement_atoms)

def test_role_years_remain_when_knowledge_scope_is_ignored(taxonomy_full11):
 text='At least 2 years experience as Software Engineer and knowledge of banking industry.'
 jd=JDExtractor(taxonomy_full11).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 validate_positive_scoring_scope(jd,ScoringConfig())
 assert len(jd.requirement_atoms)==1
 constraint=jd.requirement_atoms[0].experience_constraint
 assert constraint and constraint.duration.value==2 and constraint.role_mention_id
 assert constraint.industry_mention_id is None

def test_technical_domain_knowledge_is_still_a_real_skill(taxonomy_full11):
 text='Hiểu biết về lĩnh vực Python'
 jd=JDExtractor(taxonomy_full11).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert any(m.entity_type=='TECHNICAL_SKILL' and m.surface=='Python' for m in jd.mentions)
 assert jd.requirement_atoms
 assert not any(r.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' for r in jd.review_items)

def test_unknown_adjacent_capability_is_retained_for_review(taxonomy_full11):
 text='Am hiểu lĩnh vực ngân hàng và có khả năng sử dụng QuantumTool'
 jd=JDExtractor(taxonomy_full11).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert jd.requirement_atoms
 assert any('QuantumTool' in e.text for a in jd.requirement_atoms for e in a.evidence)
 assert any(r.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' for r in jd.review_items)

def test_unknown_technical_domain_is_not_silently_ignored(taxonomy_full11):
 text='Hiểu biết về lĩnh vực QuantumTool'
 jd=JDExtractor(taxonomy_full11).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert not any(r.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' for r in jd.review_items)
 assert jd.requirement_clauses

def test_preposed_industry_knowledge_keeps_adjacent_python(taxonomy_full11):
 text='Insurance domain knowledge and Python required.'
 jd=JDExtractor(taxonomy_full11).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 assert not any(m.entity_type=='INDUSTRY' for m in jd.mentions)
 assert any(m.surface=='Python' for m in jd.mentions)
 assert any(r.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' for r in jd.review_items)

@pytest.mark.parametrize('heading',['4. Kĩ năng','2. Kỹ Năng.'])
def test_recovered_numbered_heading_is_not_an_empty_requirement(taxonomy_full11,heading):
 jd=JDExtractor(taxonomy_full11).extract(text_document(heading+'\nPython required.'),document_id='jd',input_context='REQUIREMENTS')
 validate_positive_scoring_scope(jd,ScoringConfig())
 assert len(jd.requirement_clauses)==1
 assert jd.requirement_clauses[0].evidence[0].text=='Python required.'

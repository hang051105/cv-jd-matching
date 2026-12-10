"""Current 4.2.11 eligibility contracts plus isolated optional license logic.

License unit fixtures do not claim published/runtime taxonomy coverage.
The current release has no driving-license concepts: candidate conformance
comparison found 3 unsupported positive cases (score None, not 100).
"""
import asyncio
from datetime import date
from pathlib import Path
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.jobs.review_validation import validate_scoring_requirements
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from app.core.exceptions import WorkflowError
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

@pytest.fixture(scope='module')
def taxonomy():
 return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))


@pytest.fixture(scope='module')
def license_taxonomy():
 # Two unchanged concepts from the former r4 candidate; no full artifact dependency.
 # Source file SHA256: 7723b3e546553675eec996e349ea203a77dd9326976d52866ac402ef974c5102
 # This repository is synthetic unit-test wiring, not Mongo publication evidence.
 from app.services.taxonomy_service import TaxonomyService
 from data_pipeline.hashing import digest
 concepts = [{'concept_id': 'taxonomy_2ed32f8ef6c6a0cc7a6c876e2bb25c342543e69a318f9ad24964f9e1c3ae1600', 'entity_type': 'CERTIFICATION', 'canonical': 'Bằng lái xe hạng B1', 'aliases': ['Bằng lái B1', 'Bằng lái xe B1', "Driver's license B1", 'Driving licence B1', 'Driving License B1', 'Giấy phép lái xe hạng B1'], 'group': None}, {'concept_id': 'taxonomy_eedfbc22fe3ed1522fbe0663ce6d5e500be13a7846f05e054450c9a1767bb9f5', 'entity_type': 'CERTIFICATION', 'canonical': 'Bằng lái xe hạng B2', 'aliases': ['Bằng lái B2', 'Bằng lái xe B2', "Driver's license B2", 'Driving licence B2', 'Driving License B2', 'Giấy phép lái xe hạng B2'], 'group': None}]
 class Repository:
  async def get_version(self, version):
   return dict(version=version, status='PUBLISHED', runtime_hash=digest(concepts))
  async def verify(self, metadata):
   return concepts
 service = TaxonomyService(Repository())
 asyncio.run(service.refresh('unit-license-b1-b2'))
 return service

def extract(taxonomy,text):
 return JDExtractor(taxonomy).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')

def pipeline(taxonomy,text,cvtext):
 jd=extract(taxonomy,text);validate_scoring_requirements(jd)
 cv=CVExtractor(taxonomy).extract(text_document(cvtext),document_id='cv')
 matched=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,23))
 return jd,cv,matched,ScoringEngine().score(matched,ScoringConfig(),config_version='r4-policy',jd_metadata=jd)

@pytest.mark.parametrize('metadata',['Đang là sinh viên năm cuối','Cư trú tại Hà Nội','Sống ở Hà Nội','Age <= 30','Male or female','Giới tính: Nam'])
def test_ignored_eligibility_does_not_remove_neighboring_skill(taxonomy,metadata):
 jd=extract(taxonomy,metadata+'\nPython required.')
 assert any(m.surface=='Python' for m in jd.mentions)
 assert any(r.message.startswith('NON_SCORING_METADATA:') and metadata in r.message for r in jd.review_items)
 assert all('Python' in c.evidence[0].text for c in jd.requirement_clauses if c.requiredness=='REQUIRED')
 validate_scoring_requirements(jd)

@pytest.mark.parametrize('text',['Có bằng Đại học hoặc đang là sinh viên năm cuối.','Bachelor’s degree (or final-year student) in Information Technology or a related field.'])
def test_student_degree_jd_policy_preserves_source_and_degree(taxonomy,text):
 jd=extract(taxonomy,text);validate_scoring_requirements(jd)
 assert any(m.entity_type=='DEGREE' for m in jd.mentions)
 assert any(r.details.get('policy')=='DEGREE_STUDENT_AS_DEGREE_V1' and r.details['source_text']==text for r in jd.review_items)
 if 'Information Technology' in text:assert jd.requirement_clauses[0].expression.type=='ALL_OF'

def test_jd_student_alternative_does_not_turn_cv_student_into_graduate(taxonomy):
 text='Có bằng Đại học hoặc đang là sinh viên năm cuối.'
 _,_,_,obtained=pipeline(taxonomy,text,'Education\nTốt nghiệp Đại học')
 _,_,_,studying=pipeline(taxonomy,text,'Education\nĐang học Đại học')
 assert obtained.final_score==100
 assert studying.final_score!=100

@pytest.mark.parametrize('cvtext,full',[
 ('Chứng chỉ\nCó bằng lái xe B2',True),
 ('Chứng chỉ\nĐã có bằng lái xe B2',True),
 ('Chứng chỉ\nCó bằng lái xe B1',False),
 ('Chứng chỉ\nChưa có bằng lái xe B2',False),
 ('Chứng chỉ\nBằng lái xe B2 (chưa có)',False),
 ('Certifications\nDriving License B2: not obtained',False),
 ('Chứng chỉ\nĐang học bằng lái xe B2',False),
 ('Ngoại ngữ\nTiếng Anh B2',False),
])
def test_license_class_and_obtained_evidence(license_taxonomy,cvtext,full):
 jd,cv,matched,scored=pipeline(license_taxonomy,'Có bằng lái xe B2.',cvtext)
 assert all(m.entity_type=='CERTIFICATION' for m in jd.mentions)
 assert (scored.final_score==100) is full
 assert (matched.requirement_matches[0].status=='SATISFIED') is full

def test_license_alternative_keeps_two_certificate_classes(license_taxonomy):
 jd,_,_,score=pipeline(license_taxonomy,'Có bằng lái xe B1 hoặc B2.','Chứng chỉ\nCó bằng lái xe B2')
 assert jd.requirement_clauses[0].expression.type=='ANY_OF'
 assert len(jd.mentions)==2 and all(m.entity_type=='CERTIFICATION' for m in jd.mentions)
 assert score.final_score==100

def test_unspecified_license_grade_requires_review(license_taxonomy):
 jd=extract(license_taxonomy,'Có bằng lái xe.')
 assert any(m.entity_type=='CERTIFICATION' and not m.concept_id for m in jd.mentions)
 with pytest.raises(WorkflowError):validate_scoring_requirements(jd)

def test_bare_cefr_class_is_never_a_driving_certificate(taxonomy):
 jd=extract(taxonomy,'English B2 required.')
 assert not any(m.entity_type=='CERTIFICATION' and (m.canonical_name or '').startswith('Bằng lái') for m in jd.mentions)


@pytest.mark.parametrize('cvtext', [
 'Education\nSinh viên năm cuối Đại học',
 'Education\nĐang là sinh viên năm cuối ngành Công nghệ thông tin',
])
def test_explicit_final_year_never_fabricates_obtained_degree(taxonomy, cvtext):
 # CV assertion only; JD alternatives retain DEGREE_STUDENT_AS_DEGREE_V1.
 cv = CVExtractor(taxonomy).extract(text_document(cvtext), document_id='final-year')
 assert not any(m.entity_type == 'DEGREE' and m.assertion == 'OBTAINED' for m in cv.mentions)

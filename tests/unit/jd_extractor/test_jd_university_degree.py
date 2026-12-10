"""Explicit user minimum-degree policy on the repository release."""
import asyncio
from datetime import date
from tests.campaign_fixtures import CURRENT_TAXONOMY
import pytest
from app.domain.candidate import EducationFact
from app.domain.scoring import ScoringConfig
from app.services.jd_extractor import JDExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.jobs.review_validation import validate_scoring_requirements
from app.services.taxonomy_normalization import normalize_taxonomy_text
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from tests.unit.matching.conftest import cv_of,mention

@pytest.fixture(scope='module')
def candidate():
 return asyncio.run(taxonomy_from(CURRENT_TAXONOMY))

@pytest.mark.parametrize('degree,expected',[('Đại học',100),('Thạc sĩ',100),('Tiến sĩ',100),('Cao đẳng',0)])
def test_university_degree_minimum_with_obtained_fact(candidate,degree,expected):
 jd=JDExtractor(candidate).extract(text_document('University degree required.'),document_id='jd',input_context='REQUIREMENTS')
 validate_scoring_requirements(jd)
 concept=candidate.by_canonical[('DEGREE',normalize_taxonomy_text(degree))]['concept_id']
 m=mention(degree,kind='DEGREE',assertion='OBTAINED',concept=concept)
 cv=cv_of(m).model_copy(update={'taxonomy_version':candidate.version})
 cv.educations.append(EducationFact(id='education',degree_mention_id=m.id,assertion='OBTAINED',evidence=[m.evidence]))
 matching=MatchingEngine(candidate).match(jd,cv,reference_date=date(2026,10,23))
 scored=ScoringEngine().score(matching,ScoringConfig(),config_version='r3',jd_metadata=jd)
 assert scored.final_score==expected

def test_university_without_degree_is_not_degree_evidence(candidate):
 jd=JDExtractor(candidate).extract(text_document('Experience supporting university clients.'),document_id='jd',input_context='REQUIREMENTS')
 assert not any(m.entity_type=='DEGREE' for m in jd.mentions)

def test_equivalent_experience_alternative_keeps_existing_policy(candidate):
 jd=JDExtractor(candidate).extract(text_document('University degree or equivalent experience.'),document_id='jd',input_context='REQUIREMENTS')
 assert any(a.category=='experience' and a.resolution_status=='RESOLVED' and a.unsupported_scope is None for a in jd.requirement_atoms)

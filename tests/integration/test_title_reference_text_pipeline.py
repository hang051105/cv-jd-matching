"""Existing job-title metadata supplies only an explicitly referenced role."""
import asyncio
from pathlib import Path
from datetime import date
import pytest
from scripts.benchmark_extraction import taxonomy_from
from app.services.document_parser.text_parser import parse_text
from app.services.jobs.job_version_service import with_job_title
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.jobs.review_validation import validate_scoring_requirements
from app.domain.scoring import ScoringConfig

@pytest.fixture(scope='module')
def taxonomy():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

@pytest.mark.parametrize('text',['Có tối thiểu 01 năm ở vị trí tương đương.','At least 1 year in a similar position.'])
@pytest.mark.parametrize('role,years,expected',[('Data Analyst','01/2020 - 12/2020',100),('Accountant','01/2010 - 12/2020',0)])
def test_reference_keeps_role_duration_in_production_title_context(taxonomy,text,role,years,expected):
 parsed=with_job_title(parse_text(text),'Data Analyst')
 jd=JDExtractor(taxonomy).extract(parsed.document,document_id='jd',input_context='REQUIREMENTS')
 validate_scoring_requirements(jd)
 assert len(jd.requirement_atoms)==1
 atom=jd.requirement_atoms[0];assert atom.experience_constraint.duration.value==1
 mention=next(m for m in jd.mentions if m.id==atom.experience_constraint.role_mention_id)
 assert mention.canonical_name=='Data Analyst' and mention.evidence.section=='job_title'
 for ev in atom.evidence:assert parsed.document.canonical_text[ev.start:ev.end]==ev.text
 cv=CVExtractor(taxonomy).extract(parse_text('Experience\n'+role+' at Example\n'+years).document,document_id='cv')
 matched=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,28))
 score=ScoringEngine().score(matched,ScoringConfig(),config_version='approved-title-scope',jd_metadata=jd)
 assert score.final_score==expected

@pytest.mark.parametrize('title',[None,'Unmapped Quantum Scope Specialist'])
def test_missing_or_unknown_title_never_becomes_unrestricted_experience(taxonomy,title):
 text='Có tối thiểu 1 năm ở vị trí tương đương.';parsed=with_job_title(parse_text(text),title) if title else parse_text(text)
 jd=JDExtractor(taxonomy).extract(parsed.document,document_id='jd',input_context='REQUIREMENTS')
 from app.core.exceptions import WorkflowError
 with pytest.raises(WorkflowError):validate_scoring_requirements(jd)

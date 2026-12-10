"""Source-owned examples prove a field through actual use, not a name-only list."""
import asyncio
from datetime import date
from pathlib import Path
from decimal import Decimal
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

@pytest.fixture(scope='module')
def runtime():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

@pytest.mark.parametrize('jd_text,skill',[
 ('Có kinh nghiệm làm việc với các hệ quản trị cơ sở dữ liệu như: MySQL, PostgreSQL, MongoDB','MySQL'),
 ('Có kinh nghiệm làm việc với các hệ quản trị cơ sở dữ liệu như: MySQL, PostgreSQL, MongoDB','PostgreSQL'),
 ('Có kinh nghiệm làm việc với các framework backend như: Spring, Django, Express.js','Django'),
 ('Experience with databases such as MySQL, PostgreSQL, MongoDB','MongoDB'),
 ('Experience with Cloud Computing such as AWS or GCP','AWS'),
])
@pytest.mark.parametrize('usage',['used','stated','negated','learning','unrelated'])
def test_source_examples_respect_local_usage_and_keep_one_criterion(runtime,jd_text,skill,usage):
 jd=JDExtractor(runtime).extract(text_document(jd_text),document_id='jd-examples',input_context='REQUIREMENTS')
 assert len(jd.requirement_atoms)==1
 source={'used':f'Projects\nDatabase service\nDeveloped a service using {skill}.',
 'stated':f'Skills\n{skill}', 'negated':f'Skills\nNo knowledge of {skill}',
 'learning':f'Skills\nCurrently learning {skill}',
 'unrelated':'Projects\nService\nDeveloped a service using Docker.'}[usage]
 cv=CVExtractor(runtime).extract(text_document(source),document_id='cv-examples')
 match=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
 result=match.requirement_matches[0]
 if usage=='used':
  assert result.status=='SATISFIED'
  a=next(a for a in match.audit.values() if a.primary_candidate_mention_id)
  assert a.taxonomy_relation_direction=='JD_SOURCE_EXAMPLE'
  assert result.candidate_fact_ids
  score=ScoringEngine().score(match,ScoringConfig(),config_version='source-example',jd_metadata=jd)
  assert score.required_score==Decimal('100')
 else:
  assert result.status!='SATISFIED'
  a=next(iter(match.audit.values()))
  assert a.taxonomy_relation_direction!='JD_SOURCE_EXAMPLE'


def test_duration_on_field_is_not_proven_by_unbound_example(runtime):
 text='Có ít nhất 3 năm kinh nghiệm với cơ sở dữ liệu như MySQL, PostgreSQL.'
 jd=JDExtractor(runtime).extract(text_document(text),document_id='jd-duration',input_context='REQUIREMENTS')
 cv=CVExtractor(runtime).extract(text_document('Projects\nService\nDeveloped a service using MySQL.'),document_id='cv-duration')
 match=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
 assert not any(a.taxonomy_relation_direction=='JD_SOURCE_EXAMPLE' for a in match.audit.values())
 assert match.requirement_matches[0].status!='SATISFIED'

@pytest.mark.parametrize('text,skill',[
 ('Requirements\nCloud Computing such as AWS or GCP.\nDocker','AWS'),
 ('Requirements\nCloud Computing such as AWS or GCP.\nMySQL','AWS'),
])
def test_example_does_not_satisfy_another_independent_requirement(runtime,text,skill):
 jd=JDExtractor(runtime).extract(text_document(text),document_id='jd-local',input_context='AUTO')
 cv=CVExtractor(runtime).extract(text_document(f'Projects\nService\nDeveloped a service using {skill}.'),document_id='cv-local')
 match=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
 satisfied=[a for a in match.audit.values() if a.taxonomy_relation_direction=='JD_SOURCE_EXAMPLE']
 assert len(satisfied)==1
 assert any(m.status=='MISSING' for m in match.requirement_matches)


def test_used_assertion_without_owning_fact_does_not_prove_example(runtime):
 jd=JDExtractor(runtime).extract(text_document('Experience with databases such as MySQL, PostgreSQL'),document_id='jd-local',input_context='REQUIREMENTS')
 cv=CVExtractor(runtime).extract(text_document('Skills\nMySQL'),document_id='cv-local')
 for m in cv.mentions:m.assertion=type(m.assertion)('USED')
 match=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
 assert match.requirement_matches[0].status!='SATISFIED'
 assert not any(a.taxonomy_relation_direction=='JD_SOURCE_EXAMPLE' for a in match.audit.values())


def test_own_role_keeps_three_year_constraint_instead_of_collaboration(runtime):
 text='Có ít nhất 3 năm kinh nghiệm làm việc với vai trò Backend Developer'
 jd=JDExtractor(runtime).extract(text_document(text),document_id='jd-role',input_context='REQUIREMENTS')
 assert len(jd.requirement_atoms)==1
 atom=jd.requirement_atoms[0]
 role=next(m for m in jd.mentions if m.id==atom.experience_constraint.role_mention_id)
 assert role.surface=='Backend Developer' and role.concept_id
 assert atom.experience_constraint.duration.value==3
 assert not any(m.entity_type=='CAPABILITY' or 'INTERACTION_RECIPIENT' in m.detection_reasons for m in jd.mentions)

@pytest.mark.parametrize('text,skill',[
 ('Relevant experience with relational databases such as MySQL or PostgreSQL, including schema design and query optimization.','MySQL'),
 ('Cài đặt cấu hình databases như PostgreSQL, MySQL, SQL Server.','MySQL'),
 ('Hiểu biết về Network như cấu hình router, switch, firewall.','firewall'),
 ('Hiểu biết về các công cụ DevOps như Docker, Kubernetes và quy trình CI/CD.','Docker'),
])
def test_example_name_alone_does_not_prove_action_or_independent_process(runtime,text,skill):
 jd=JDExtractor(runtime).extract(text_document(text),document_id='jd-action',input_context='REQUIREMENTS')
 cv=CVExtractor(runtime).extract(text_document(f'Projects\nService\nDeveloped a service using {skill}.'),document_id='cv-action')
 match=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
 assert not any(a.taxonomy_relation_direction=='JD_SOURCE_EXAMPLE' for a in match.audit.values())
 assert match.requirement_matches[0].status!='SATISFIED'

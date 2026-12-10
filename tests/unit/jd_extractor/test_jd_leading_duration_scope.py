"""Leading experience quantities retain named scopes and generic controls."""
from datetime import date
from tests.campaign_fixtures import source_input
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.evaluation_integrity import text_document
from tests.unit.jd_extractor.test_full_it_industry_knowledge import taxonomy_full11

def extract(tax,text):return JDExtractor(tax).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')

@pytest.mark.parametrize('text,term,years',[
 ('Có ít nhất 1 năm kinh nghiệm thi công tại công trường.','thi công tại công trường',1),
 ('At least 2 years of experience with QuantumTool.','QuantumTool',2),
 ('At least 2 years of experience with Python.','Python',2),
 ('Ít nhất 2 năm kinh nghiệm làm việc với QuantumTool.','QuantumTool',2),
])
def test_leading_duration_is_bound_to_named_object(taxonomy_full11,text,term,years):
 jd=extract(taxonomy_full11,text)
 assert any(m.surface==term for m in jd.mentions)
 assert any(a.skill_duration and a.skill_duration.value==years for a in jd.requirement_atoms)
 assert not any(a.experience_constraint and not a.experience_constraint.role_mention_id for a in jd.requirement_atoms)

@pytest.mark.parametrize('text',[
 'Có từ 2 năm kinh nghiệm trở lên.',
 'At least 2 years of experience required.',
 'At least 2 years of experience is preferred.',
 'Ít nhất 2 năm kinh nghiệm làm việc.',
])
def test_generic_work_and_requirement_modifiers_are_not_named_objects(taxonomy_full11,text):
 jd=extract(taxonomy_full11,text)
 assert not any(m.entity_type=='TECHNICAL_SKILL' for m in jd.mentions)
 assert any(a.experience_constraint and a.experience_constraint.duration.value==2 for a in jd.requirement_atoms)

def test_mixed_overall_and_site_years_preserve_both_constraints(taxonomy_full11):
 jd=extract(taxonomy_full11,'Kinh nghiệm 2 năm, có ít nhất 1 năm kinh nghiệm thi công tại công trường.')
 assert any(a.skill_duration and a.skill_duration.value==1 for a in jd.requirement_atoms)
 constraints=[a.experience_constraint.duration.value for a in jd.requirement_atoms if a.experience_constraint]
 constraints.extend(q['normalized']['value'] for r in jd.review_items for q in r.details.get('quantities',[]))
 assert 2 in constraints

def test_unrelated_accounting_years_never_satisfy_site_construction(taxonomy_full11):
 jd=extract(taxonomy_full11,'Có ít nhất 1 năm kinh nghiệm thi công tại công trường.')
 cv=CVExtractor(taxonomy_full11).extract(text_document('Experience\nAccountant at Example\n01/2018 - 12/2024\nAccounting'),document_id='cv')
 matched=MatchingEngine(taxonomy_full11).match(jd,cv,reference_date=date(2026,10,23))
 scored=ScoringEngine().score(matched,ScoringConfig(),config_version='r7-scope',jd_metadata=jd)
 assert scored.final_score is None

def test_actual_former_pass_source_keeps_site_scope_for_review(taxonomy_full11):
 row=source_input('test_jd_leading_duration_scope','tinix-2881bbea3244cad40d806d06')
 jd=extract(taxonomy_full11,row['text'])
 assert any(a.skill_duration and a.skill_duration.value==1 for a in jd.requirement_atoms)
 assert any('thi công' in m.surface for m in jd.mentions)

def test_explicit_role_duration_keeps_role_authority(taxonomy_full11):
 jd=extract(taxonomy_full11,'At least 2 years experience as Software Engineer.')
 assert any(a.experience_constraint and a.experience_constraint.role_mention_id for a in jd.requirement_atoms)
 assert not any(a.skill_duration for a in jd.requirement_atoms)

@pytest.mark.parametrize('text',[
 'Kinh nghiệm 3 năm làm thi công tại công trường.',
 'Prior experience of at least 2 years in QuantumTool.',
 'Kinh nghiệm tối thiểu 2 năm ở công ty phần mềm.',
])
def test_unrecognized_scope_never_falls_back_to_any_career(taxonomy_full11,text):
 jd=extract(taxonomy_full11,text)
 cv=CVExtractor(taxonomy_full11).extract(text_document('Experience\nAccountant at Example\n01/2018 - 12/2024\nAccounting'),document_id='cv')
 matched=MatchingEngine(taxonomy_full11).match(jd,cv,reference_date=date(2026,10,23))
 score=ScoringEngine().score(matched,ScoringConfig(),config_version='scope-guard',jd_metadata=jd)
 assert score.final_score is None
 assert (any(a.skill_duration or a.experience_constraint for a in jd.requirement_atoms)
     or any(q.get('normalized',{}).get('value') for r in jd.review_items for q in r.details.get('quantities',[])))

@pytest.mark.parametrize('text',[
 'At least 2 years experience and strong communication skills.',
 "At least 2 years experience and a Bachelor's degree.",
 'Good communication skills and at least 2 years experience.',
])
def test_independent_known_criteria_do_not_become_experience_objects(taxonomy_full11,text):
 jd=extract(taxonomy_full11,text)
 atoms=[a for a in jd.requirement_atoms if a.experience_constraint]
 assert atoms and all(a.unsupported_scope is None for a in atoms)

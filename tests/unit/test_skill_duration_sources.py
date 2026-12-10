"""Source-to-scoring controls for multisource repairs and skill-specific time."""
from datetime import date
from decimal import Decimal
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from tests.unit.test_taxonomy_normalization import load,concept,document

@pytest.fixture
def taxonomy():
 return load([concept('Python',kind='TECHNICAL_SKILL'),concept('Docker',kind='TECHNICAL_SKILL'),
  concept('Developer',kind='ROLE'),concept('Accountant',kind='ROLE'),concept('Senior DevOps Engineer',kind='ROLE')])

def score(taxonomy,jd,cv):
 j=JDExtractor(taxonomy).extract(document('Requirements\n'+jd),document_id='jd')
 c=CVExtractor(taxonomy).extract(document(cv),document_id='cv')
 m=MatchingEngine(taxonomy).match(j,c,reference_date=date(2026,10,23))
 return ScoringEngine().score(m,ScoringConfig(),config_version='test',jd_metadata=j)

def test_duration_uses_only_owning_employment(taxonomy):
 result=score(taxonomy,'3 years using Python','Work Experience\nAccountant | A\nJan 2010 - Dec 2019\nAccounting\nDeveloper | B\nJan 2020 - Dec 2020\nPython')
 assert result.final_score.quantize(Decimal('.01'))==Decimal('33.33')
 inputs=result.requirement_scores[0].inputs
 assert inputs['skill_duration_months']=='12'
 assert Decimal(inputs['required_skill_duration_months'])==36

def test_overlap_not_double_counted(taxonomy):
 result=score(taxonomy,'3 years using Python','Work Experience\nDeveloper | A\nJan 2020 - Dec 2021\nPython\nDeveloper | B\nJan 2021 - Dec 2022\nPython')
 assert result.final_score==Decimal('100.00')
 assert result.requirement_scores[0].inputs['skill_duration_months']=='36'

def test_undated_skill_does_not_borrow_entire_career(taxonomy):
 result=score(taxonomy,'3 years using Python','Work Experience\nAccountant | A\nJan 2010 - Dec 2025\nAccounting\nSkills\nPython')
 # Human-approved 3-month floor replaces UNKNOWN, without borrowing 16 years
 # of accounting. Keep the existing stated_technical evidence weight of .85.
 assert result.final_score.quantize(Decimal('.01'))==Decimal('7.08')
 inputs=result.requirement_scores[0].inputs
 assert inputs['assumed_duration_months']=='3'
 assert inputs['duration_policy']=='CV_POSITIVE_EVIDENCE_DURATION_FLOOR_3_MONTHS_V1'

def test_no_number_keeps_existing_skill_score(taxonomy):
 assert score(taxonomy,'Python','Skills\nPython').final_score==Decimal('85.00')

def test_negation_cannot_contribute_duration(taxonomy):
 result=score(taxonomy,'3 years using Python','Work Experience\nDeveloper | A\nJan 2010 - Dec 2025\nPython: never used')
 assert result.final_score==Decimal('0.00')

def test_source_field_heading_and_independent_sentences(taxonomy):
 value=JDExtractor(taxonomy).extract(document('Your skills and experience\nCó kinh nghiệm Python. Thành thạo Docker.\nWhy you’ll love working here\nPython training'),document_id='jd')
 active=[c for c in value.requirement_clauses if c.requiredness in ('REQUIRED','PREFERRED')]
 assert len(active)==2
 assert all(c.expression.type=='ATOM' for c in active)

def test_known_seniority_title_is_supported_without_aliasing_to_junior(taxonomy):
 value=JDExtractor(taxonomy).extract(document('Requirements\n3 years as Senior DevOps Engineer'),document_id='jd')
 atom=next(a for a in value.requirement_atoms if a.experience_constraint)
 assert atom.unsupported_scope is None
 assert next(m for m in value.mentions if m.id==atom.experience_constraint.role_mention_id).canonical_name=='Senior DevOps Engineer'

@pytest.mark.parametrize('body,expected',[
 ('Work Experience\nDeveloper | A\nJan 2020 - Dec 2020\nPython\nDeveloper | B\nJan 2022 - Dec 2022\nPython',Decimal('66.67')),
 ('Work Experience\nDeveloper | A (Internship)\nJan 2020 - Dec 2022\nPython',Decimal('0.00')),
])
def test_gaps_and_internship_follow_explicit_policy(taxonomy,body,expected):
 result=score(taxonomy,'3 years using Python',body)
 assert result.final_score.quantize(Decimal('.01'))==expected

def test_projects_do_not_become_professional_skill_duration(taxonomy):
 result=score(taxonomy,'3 years using Python','Projects\nExample\nJan 2020 - Dec 2022\nPython')
 assert result.final_score is None
 assert 'DURATION_NOT_VERIFIED' in result.requirement_scores[0].diagnostics

def test_strict_gt_boundary_uses_existing_policy(taxonomy):
 result=score(taxonomy,'over 3 years using Python','Work Experience\nDeveloper | A\nJan 2020 - Dec 2022\nPython')
 assert result.final_score==Decimal('95.00')

def test_missing_employment_dates_use_disclosed_floor_not_zero(taxonomy):
 result=score(taxonomy,'3 years using Python','Work Experience\nDeveloper | A\nPython')
 assert result.final_score.quantize(Decimal('.01'))==Decimal('8.33')
 assert result.requirement_scores[0].inputs['assumed_duration_months']=='3'
 assert result.requirement_scores[0].inputs['duration_origin']=='POLICY_ASSUMPTION_NOT_VERIFIED_DATES'

def test_unbound_summary_amount_has_visible_diagnostic(taxonomy):
 result=JDExtractor(taxonomy).extract(document('Job summary\nCandidate needs at least 8 years of professional experience.\nRequirements\nPython'),document_id='jd')
 item=next(r for r in result.review_items if r.message.startswith('UNBOUND_SOURCE_DURATION:'))
 assert item.details['source_constraint']['value']==8
 assert item.details['evidence']['text']=='at least 8 years'

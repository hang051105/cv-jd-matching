"""Actual Vietnamese upper-bound tails retain LTE, including source evidence."""
from datetime import date
from tests.campaign_fixtures import source_input
import pytest
from tests.unit.jd_extractor.test_jd_leading_duration_scope import extract
from tests.unit.jd_extractor.test_full_it_industry_knowledge import taxonomy_full11
from app.services.cv_extractor import CVExtractor
from scripts.evaluation_integrity import text_document
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig

@pytest.mark.parametrize('text',['Kinh nghiệm 1 năm trở xuống.','Python 1 năm trở xuống.'])
def test_upper_tail_produces_lte_without_fake_tail_skill(taxonomy_full11,text):
 jd=extract(taxonomy_full11,text)
 constraints=[a.skill_duration or (a.experience_constraint.duration if a.experience_constraint else None) for a in jd.requirement_atoms]
 assert any(c and c.comparator.value=='LTE' and c.value==1 for c in constraints)
 assert not any('trở xuống' in m.surface for m in jd.mentions)

@pytest.mark.parametrize('identifier',['tinix-38218492fd0e9c98469c0bc4','tinix-3404bfe77c9b56a61ba0ce87','tinix-df5cbf29332ba8ca6e7205f9'])
def test_actual_source_preserves_upper_comparator_even_if_other_review_remains(taxonomy_full11,identifier):
 row=source_input('test_jd_upper_bound_tail',identifier);jd=extract(taxonomy_full11,row['text'])
 def constraints(x):
  if isinstance(x,dict):
   if 'comparator' in x:yield x
   for v in x.values():yield from constraints(v)
  elif isinstance(x,list):
   for v in x:yield from constraints(v)
 assert any(c['comparator']=='LTE' and c['value']==1 for c in constraints(jd.model_dump(mode='json')))

@pytest.mark.parametrize('period,expected',[('01/2018 - 12/2024',0),('01/2024 - 06/2024',100)])
def test_skill_upper_tail_uses_existing_hard_cap_policy(taxonomy_full11,period,expected):
 jd=extract(taxonomy_full11,'Python 1 năm trở xuống.')
 cv=CVExtractor(taxonomy_full11).extract(text_document('Experience\nSoftware Engineer at Example\n'+period+'\nPython'),document_id='cv')
 matched=MatchingEngine(taxonomy_full11).match(jd,cv,reference_date=date(2026,10,23))
 score=ScoringEngine().score(matched,ScoringConfig(),config_version='r10-upper',jd_metadata=jd)
 assert score.final_score==expected

"""Explicit no-order scoring policy; each role still needs its own dated evidence."""
from decimal import Decimal
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.jobs.review_validation import validate_scoring_requirements
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.evaluation_integrity import text_document
from .test_matching_experience import jobs
from .conftest import cv_of,mention

@pytest.mark.parametrize('connector',['followed by','and subsequently','and'])
@pytest.mark.parametrize('mode',['reverse','overlap','short','undated','unrelated'])
def test_role_year_thresholds_ignore_order_but_preserve_scope(taxonomy,run,connector,mode):
 text=f'At least 2 years experience as Backend {connector} at least 1 year experience as Frontend'
 jd=JDExtractor(taxonomy).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 validate_scoring_requirements(jd)
 if mode=='reverse':
  cv=jobs(dict(role='Frontend',start='2020-01-01',end='2021-01-01'),dict(role='Backend',start='2021-01-01',end='2023-01-01'))
 elif mode=='overlap':
  cv=jobs(dict(role='Frontend',start='2020-01-01',end='2021-01-01'),dict(role='Backend',start='2020-01-01',end='2022-01-01'))
 elif mode=='short':
  cv=jobs(dict(role='Frontend',start='2020-01-01',end='2021-01-01'),dict(role='Backend',start='2021-01-01',end='2022-01-01'))
 elif mode=='undated':cv=jobs(dict(role='Backend',start=None,end=None),dict(role='Frontend',start=None,end=None))
 else:cv=jobs(dict(role='Accounting',start='2010-01-01',end='2025-01-01'))
 matched=run(jd,cv)
 scored=ScoringEngine().score(matched,ScoringConfig(),config_version='r3-policy',jd_metadata=jd)
 # ROLE_CREDIT_TIERS_V1 (20/11/2026): Backend gets its 12 exact months (0.5); the
 # Frontend months (same group, 0.25 x 24 = 6) do not raise it. Mean with Frontend 1.0.
 assert scored.requirement_scores[0].score=={'reverse':Decimal(1),'overlap':Decimal(1),'short':Decimal('.75'),'undated':Decimal('.1875'),'unrelated':Decimal(0)}[mode]
 assert jd.requirement_clauses[0].evidence[0].text==text

def test_unquantified_management_is_not_general_career(taxonomy,run):
 jd=JDExtractor(taxonomy).extract(text_document('At least 3 years management experience.'),document_id='jd',input_context='REQUIREMENTS')
 assert any(a.unsupported_scope for a in jd.requirement_atoms)
 matched=run(jd,jobs(dict(role='Accounting',start='2010-01-01',end='2025-01-01')))
 assert matched.requirement_matches[0].status!='SATISFIED'

def test_role_claim_without_linked_dates_uses_floor_without_inventing_history(taxonomy,run):
 jd=JDExtractor(taxonomy).extract(text_document('At least 2 years experience as Backend'),document_id='jd',input_context='REQUIREMENTS')
 cv=cv_of(mention('Backend','ROLE',assertion='STATED'))
 matched=run(jd,cv)
 scored=ScoringEngine().score(matched,ScoringConfig(),config_version='r3-policy',jd_metadata=jd)
 assert matched.requirement_matches[0].status=='PARTIAL'
 assert scored.final_score==Decimal('12.5')
 assert scored.requirement_scores[0].inputs['assumed_duration_months']=='3'

"""FULL-11 knowledge is not proof of having worked in the industry."""
import asyncio
from tests.campaign_fixtures import CURRENT_TAXONOMY, source_input
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from datetime import date

@pytest.fixture(scope='module')
def taxonomy_full11():
 return asyncio.run(taxonomy_from(CURRENT_TAXONOMY))

@pytest.mark.parametrize('text',['Hiểu biết về lĩnh vực ngân hàng','Am hiểu lĩnh vực bảo hiểm','Knowledge of insurance industry'])
def test_industry_knowledge_never_gets_employment_credit(taxonomy_full11,text):
 jd=JDExtractor(taxonomy_full11).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')
 atoms=[a for a in jd.requirement_atoms if any(m.id in a.mention_ids and m.entity_type=='INDUSTRY' for m in jd.mentions)]
 assert not atoms
 assert not jd.requirement_atoms
 assert any(r.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' and r.details['evidence']['text']==text for r in jd.review_items)
 cv=CVExtractor(taxonomy_full11).extract(text_document('Experience\nSoftware Engineer at Bank\n01/2020 - 01/2025\nBanking industry'),document_id='cv')
 match=MatchingEngine(taxonomy_full11).match(jd,cv,reference_date=date(2026,10,23))
 score=ScoringEngine().score(match,ScoringConfig(),config_version='full11',jd_metadata=jd)
 assert all(r.score is None for r in score.requirement_scores)

def test_real_full11_source_preserves_knowledge_scope(taxonomy_full11):
 sid='it_job_posting-e301aca60fd62fedeebf0e2b'
 row=source_input('test_full_it_industry_knowledge',sid)
 result=JDExtractor(taxonomy_full11).extract(text_document(row['text']),document_id=sid,input_context=row['input_context'])
 assert any(r.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' and 'Hiểu biết về lĩnh vực ngân hàng' in r.details['evidence']['text'] for r in result.review_items)

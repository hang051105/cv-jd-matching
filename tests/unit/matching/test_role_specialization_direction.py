"""Reviewed specialized role proves the general role, never the reverse."""
import asyncio
from datetime import date
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.5.json')))


def run(runtime,jdrole,cvrole):
    jd=JDExtractor(runtime).extract(text_document('5 years as '+jdrole+'.'),document_id='specialization',input_context='REQUIREMENTS')
    cv=CVExtractor(runtime).extract(text_document('Experience\n'+cvrole+' at Example\n01/2020 - 12/2024'),document_id='cv')
    m=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    s=ScoringEngine().score(m,ScoringConfig(),config_version='approved-role-direction',jd_metadata=jd)
    return m,s


def test_senior_business_analyst_counts_fully_for_ba(runtime):
    matched,score=run(runtime,'Business Analyst','Senior BA')
    assert matched.requirement_matches[0].status=='SATISFIED'
    assert score.requirement_scores[0].score==1
    detail=next(d for d in matched.audit.values() if d.temporal)
    assert detail.temporal.known_months==60
    assert detail.temporal.relevant_months==60


def test_general_ba_is_not_fully_senior_ba(runtime):
    matched,score=run(runtime,'Senior Business Analyst','BA')
    assert matched.requirement_matches[0].status!='SATISFIED'
    assert score.requirement_scores[0].score is None or score.requirement_scores[0].score<1

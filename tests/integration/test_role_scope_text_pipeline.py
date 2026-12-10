"""Source abbreviations -> role scope -> dated CV -> scoring; no live services."""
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
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.6.json')))


def test_general_role_and_seniority_choice_keep_each_threshold(runtime):
    source='5 năm kinh nghiệm BA, trong đó 2 năm ở vị trí Senior/Lead BA.'
    jd=JDExtractor(runtime).extract(text_document(source),document_id='role-scope',input_context='REQUIREMENTS')
    assert sorted(float(a.experience_constraint.duration.value) for a in jd.requirement_atoms if a.experience_constraint)==[2,2,5]
    cv=CVExtractor(runtime).extract(text_document('Experience\nSenior BA at Example\n01/2018 - 12/2023'),document_id='senior-cv')
    m=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    assert m.requirement_matches and all(x.status=='SATISFIED' for x in m.requirement_matches)
    score=ScoringEngine().score(m,ScoringConfig(),config_version='reviewed-seniority-direction',jd_metadata=jd)
    assert score.requirement_scores and all(x.score==1 for x in score.requirement_scores)

"""TEXT -> JD/CV -> matching/scoring: scope and hard caps are preserved."""
import asyncio
from pathlib import Path
from datetime import date
from decimal import Decimal
import pytest
from app.services.document_parser.text_parser import parse_text
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from app.domain.candidate import EducationFact
from scripts.benchmark_extraction import taxonomy_from
from tests.unit.matching.conftest import mention,cv_of
from app.services.taxonomy_normalization import normalize_taxonomy_text

@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

@pytest.mark.parametrize('dates,expected_score,expected_months',[
    ('01/2020 - 12/2021',Decimal('100'), '24'),
    ('01/2020 - 12/2023',Decimal('0'), '48'),
])
def test_direct_vietnamese_usage_retains_hard_cap(runtime,dates,expected_score,expected_months):
    jd=JDExtractor(runtime).extract(parse_text('Requirements\n1–3 năm sử dụng Apache Superset.').document,document_id='jd')
    cv=CVExtractor(runtime).extract(parse_text('Experience\nSoftware Engineer at Example\n'+dates+'\nUsed Apache Superset for dashboards.').document,document_id='cv')
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    scored=ScoringEngine().score(matched,ScoringConfig(),config_version='continuation',jd_metadata=jd)
    assert scored.final_score==expected_score
    assert scored.requirement_scores[0].inputs['skill_duration_months']==expected_months
    assert scored.requirement_scores[0].inputs['maximum_skill_duration_months']=='36.0'
    assert not any(i.mandatory and i.message.startswith(('UNSUPPORTED_QUANTITY_SCOPE:','SKILL_DURATION_BOUND:')) for i in jd.review_items)

def test_undated_cv_does_not_prove_an_upper_bound(runtime):
    jd=JDExtractor(runtime).extract(parse_text('Requirements\n1–3 năm sử dụng Apache Superset.').document,document_id='jd')
    cv=CVExtractor(runtime).extract(parse_text('Skills\nApache Superset').document,document_id='cv')
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    assert matched.requirement_matches[0].status=='UNKNOWN'
    assert all(f.start_date is None and f.end_date is None for f in cv.employments)

@pytest.mark.parametrize('degree,major,satisfied',[
    ('Đại học','Khoa học máy tính',True),
    ('Thạc sĩ','Khoa học máy tính',True),
    (None,'Khoa học máy tính',False),
    ('Đại học',None,False),
    ('Cao đẳng','Khoa học máy tính',False),
])
def test_degree_threshold_never_allows_major_to_replace_degree(runtime,degree,major,satisfied):
    jd=JDExtractor(runtime).extract(parse_text("Requirements\nBachelor's Degree or above in Computer Science, Information Technology.").document,document_id='jd')
    def make(name,kind):
        c=runtime.by_canonical[(kind,normalize_taxonomy_text(name))]
        return mention(name,kind=kind,concept=c['concept_id'],assertion='OBTAINED')
    dm=make(degree,'DEGREE') if degree else None
    mm=make(major,'MAJOR') if major else None
    ms=[m for m in [dm,mm] if m]
    cv=cv_of(*ms).model_copy(update={'taxonomy_version':runtime.version})
    cv.educations.append(EducationFact(id='education',degree_mention_id=dm.id if dm else None,major_mention_id=mm.id if mm else None,assertion='OBTAINED',evidence=[m.evidence for m in ms]))
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    scored=ScoringEngine().score(matched,ScoringConfig(),config_version='continuation',jd_metadata=jd)
    assert (matched.requirement_matches[0].status=='SATISFIED') is satisfied
    if satisfied:assert scored.final_score==Decimal('100')
    else:assert scored.final_score is None or scored.final_score<Decimal('100')

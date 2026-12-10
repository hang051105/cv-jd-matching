"""Human policy: one disclosed three-month floor, never fabricated work dates."""
import asyncio
from datetime import date
from decimal import Decimal,localcontext
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig

POLICY='CV_POSITIVE_EVIDENCE_DURATION_FLOOR_3_MONTHS_V1'


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.6.json')))


def evaluate(runtime,jdtext,cvtext):
    jd=JDExtractor(runtime).extract(text_document(jdtext),document_id='floor-jd',input_context='REQUIREMENTS')
    cv=CVExtractor(runtime).extract(text_document(cvtext),document_id='floor-cv')
    m=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    s=ScoringEngine().score(m,ScoringConfig(),config_version='user-duration-floor-3-months',jd_metadata=jd)
    return cv,m,s


@pytest.mark.parametrize('cvtext,expected',[
    # Existing default stated_technical weight is 0.85; preserve it.
    ('Skills\nSQL',Decimal('0.10625')),
    ('Skills\nSQL, SQL',Decimal('0.10625')),
    ('Experience\nSoftware Engineer at Example\nUsed SQL for data analysis.',Decimal('0.125')),
])
def test_stated_and_used_skill_get_one_disclosed_floor(runtime,cvtext,expected):
    cv,m,s=evaluate(runtime,'2 years SQL.',cvtext)
    assert m.requirement_matches[0].status=='PARTIAL'
    assert s.requirement_scores[0].score==expected
    inputs=s.requirement_scores[0].inputs
    assert inputs['duration_policy']==POLICY
    assert inputs['assumed_duration_months']=='3'
    assert all(f.start_date is None and f.end_date is None for f in cv.employments)
    assert all(d.temporal is None or d.temporal.known_months==0 for d in m.audit.values())


@pytest.mark.parametrize('cvtext',[
    'Experience\nProject Manager at Example',
    'Profile\n3 years management experience.',
])
def test_compatible_undated_management_gets_same_floor(runtime,cvtext):
    cv,m,s=evaluate(runtime,'2 years management experience.',cvtext)
    assert m.requirement_matches[0].status=='PARTIAL'
    assert s.requirement_scores[0].score==Decimal('0.125')
    assert s.requirement_scores[0].inputs['assumed_duration_months']=='3'
    assert all(f.start_date is None and f.end_date is None for f in cv.employments)


@pytest.mark.parametrize('jdtext,cvtext,expected',[
    ('2 months SQL.','Skills\nSQL',Decimal('0.85')),
    ('3 months management experience.','Experience\nProject Manager at Example',Decimal('1')),
])
def test_floor_can_satisfy_short_minimum_without_changing_evidence_weight(runtime,jdtext,cvtext,expected):
    _,m,s=evaluate(runtime,jdtext,cvtext)
    assert m.requirement_matches[0].status=='SATISFIED'
    assert s.requirement_scores[0].score==expected
    assert s.requirement_scores[0].inputs['duration_policy']==POLICY


@pytest.mark.parametrize('jdtext,cvtext',[
    ('Less than 2 years SQL.','Skills\nSQL'),
    ('At most 2 years management experience.','Experience\nProject Manager at Example'),
])
def test_floor_does_not_prove_hard_upper_bound(runtime,jdtext,cvtext):
    _,m,s=evaluate(runtime,jdtext,cvtext)
    assert m.requirement_matches[0].status=='UNKNOWN'
    assert s.requirement_scores[0].score is None
    assert s.requirement_scores[0].inputs.get('duration_policy')!=POLICY


@pytest.mark.parametrize('cvtext',[
    'Skills\nPython',
    'Skills\nNever used SQL',
    'Skills\nCurrently learning SQL',
    'Skills\nPostgreSQL',
])
def test_no_floor_for_absence_negation_learning_or_related_concept(runtime,cvtext):
    _,_,s=evaluate(runtime,'2 years SQL.',cvtext)
    assert not any(x.inputs.get('duration_policy')==POLICY for x in s.requirement_scores)


def test_actual_dated_duration_wins_over_assumption(runtime):
    _,_,s=evaluate(runtime,'2 years SQL.','Experience\nSoftware Engineer at Example\n01/2020 - 02/2020\nUsed SQL for queries.')
    with localcontext() as ctx:
        ctx.prec=34
        assert s.requirement_scores[0].score==Decimal(2)/Decimal(24)
    assert s.requirement_scores[0].inputs.get('duration_policy')!=POLICY


@pytest.mark.parametrize('jdtext,cvtext',[
    ('2 years SQL.','Experience\nSoftware Engineer Intern at Example\n01/2020 - 12/2020\nUsed SQL.'),
    ('2 years SQL.','Projects\nExample\n01/2020 - 12/2020\nUsed SQL.'),
    ('2 years management experience.','Experience\nProject Manager Intern at Example'),
    ('2 years management experience.','Skills\nSQL'),
])
def test_floor_never_overrides_professional_exclusions_or_creates_a_role(runtime,jdtext,cvtext):
    _,_,s=evaluate(runtime,jdtext,cvtext)
    assert not any(x.inputs.get('duration_policy')==POLICY for x in s.requirement_scores)


def test_partial_verified_and_undated_jobs_use_floor_not_sum(runtime):
    source=('Experience\nSoftware Engineer at A\n01/2020 - 02/2020\nUsed SQL.\n'
            'Software Engineer at B\nUsed SQL.')
    _,m,s=evaluate(runtime,'2 years SQL.',source)
    assert s.requirement_scores[0].score==Decimal('0.125')
    assert s.requirement_scores[0].inputs['measured_duration_months'] in ('2','2.0')
    assert s.requirement_scores[0].inputs['effective_duration_months']=='3'
    assert next(d for d in m.audit.values() if d.temporal).temporal.known_months==2


def test_mobile_role_without_direct_skill_duration_gets_three_months():
    runtime = asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.12.json')))
    _, matching, scores = evaluate(runtime, 'Tối thiểu 3 năm kinh nghiệm làm Mobile.',
        'Experience\nMobile Developer at Example\nDeveloped Android applications.')
    assert matching.requirement_matches[0].status == 'PARTIAL'
    assert scores.requirement_scores[0].inputs['assumed_duration_months'] == '3'
    assert scores.final_score is not None

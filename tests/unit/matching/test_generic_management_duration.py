"""User selected generic management through existing role/date contracts."""
import asyncio
from pathlib import Path
from datetime import date
from decimal import Decimal,localcontext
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
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.4.json')))


def evaluate(runtime,cvtext,jdtext='Có ít nhất 3 năm kinh nghiệm quản lý.'):
    jd=JDExtractor(runtime).extract(text_document(jdtext),document_id='management',input_context='REQUIREMENTS')
    assert any(a.experience_constraint and a.experience_constraint.role_mention_id for a in jd.requirement_atoms)
    assert not any(a.unsupported_scope for a in jd.requirement_atoms)
    cv=CVExtractor(runtime).extract(text_document(cvtext),document_id='cv')
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,27))
    scored=ScoringEngine().score(matched,ScoringConfig(),config_version='generic-management',jd_metadata=jd)
    return jd,matched,scored


def test_three_dated_manager_years_satisfy_generic_management(runtime):
    _,matched,scored=evaluate(runtime,'Experience\nEngineering Manager at Example\n01/2020 - 12/2022')
    assert matched.requirement_matches[0].status=='SATISFIED'
    assert scored.requirement_scores[0].score==1


def test_engineer_years_do_not_inflate_manager_duration(runtime):
    _,matched,scored=evaluate(runtime,'Experience\nEngineering Manager at Example\n01/2020 - 12/2020\nSoftware Engineer at Other\n01/2010 - 12/2019')
    detail=next(d for d in matched.audit.values() if d.temporal)
    assert detail.temporal.known_months==12
    with localcontext() as context:
        context.prec=34
        assert scored.requirement_scores[0].score==Decimal(1)/Decimal(3)


def test_people_and_project_manager_intervals_union_without_double_count(runtime):
    _,matched,_=evaluate(runtime,'Experience\nEngineering Manager at Example\n01/2020 - 12/2021\nProject Manager at Other\n01/2021 - 12/2022')
    assert next(d for d in matched.audit.values() if d.temporal).temporal.known_months==36


def test_manager_missing_dates_uses_disclosed_floor(runtime):
    _,matched,scored=evaluate(runtime,'Experience\nEngineering Manager at Example')
    assert matched.requirement_matches[0].status=='PARTIAL'
    with localcontext() as context:
        context.prec=34
        assert scored.requirement_scores[0].score==Decimal(3)/Decimal(36)
    assert next(d for d in matched.audit.values() if d.temporal).temporal.known_months==0


def test_undated_management_claim_remains_unverified(runtime):
    _,matched,scored=evaluate(runtime,'Profile\n3 years management experience.')
    assert matched.requirement_matches[0].status=='PARTIAL'
    with localcontext() as context:
        context.prec=34
        assert scored.requirement_scores[0].score==Decimal(3)/Decimal(36)
    assert scored.requirement_scores[0].inputs['duration_complete'] is False


def test_management_uses_same_hard_upper_bound(runtime):
    _,matched,scored=evaluate(runtime,'Experience\nProject Manager at Example\n01/2020 - 12/2022',
        'Không quá 2 năm kinh nghiệm quản lý.')
    assert matched.requirement_matches[0].status=='MISSING'
    assert scored.requirement_scores[0].score==0


def test_technical_object_management_is_not_a_manager_role(runtime):
    jd=JDExtractor(runtime).extract(text_document('3 năm kinh nghiệm quản lý cấu hình hệ thống.'),document_id='object',input_context='REQUIREMENTS')
    assert not any(m.entity_type=='ROLE' and m.canonical_name=='Manager' for m in jd.mentions)


@pytest.mark.parametrize('source',[
    'At least 3 years management experience.',
    'At least 3 years of project management experience.',
    'Management experience for at least 3 years.',
    'At least 3 years experience as a Manager.',
    '3 years of technical team management experience.',
    '3 years in managing contractors and small team.',
])
def test_generic_english_management_sources_bind_only_their_quantity(runtime,source):
    _,matched,_=evaluate(runtime,'Experience\nProject Manager at Example\n01/2020 - 12/2022',source)
    assert matched.requirement_matches[0].status=='SATISFIED'


def test_other_career_amount_does_not_inherit_management_scope(runtime):
    text='5 years of total experience and 2 years management experience.'
    jd=JDExtractor(runtime).extract(text_document(text),document_id='two-scopes',input_context='REQUIREMENTS')
    constraints=[a.experience_constraint for a in jd.requirement_atoms if a.experience_constraint]
    total=next(c for c in constraints if c.duration.value==5)
    management=next(c for c in constraints if c.duration.value==2)
    assert total.role_mention_id is None
    assert management.role_mention_id is not None


def test_role_negation_cannot_establish_management_years(runtime):
    from app.domain.common import CandidateAssertion
    jd=JDExtractor(runtime).extract(text_document('3 năm kinh nghiệm quản lý.'),document_id='negated-role',input_context='REQUIREMENTS')
    cv=CVExtractor(runtime).extract(text_document('Experience\nEngineering Manager at Example\n01/2020 - 12/2022'),document_id='cv')
    for m in cv.mentions:
        if m.entity_type=='ROLE':m.assertion=CandidateAssertion.NEGATED
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,27))
    assert next(d for d in matched.audit.values() if d.temporal).temporal.known_months==0


def test_management_schema_is_unchanged():
    from app.domain.requirement import ExperienceConstraint
    assert set(ExperienceConstraint.model_fields)=={'duration','role_mention_id','industry_mention_id'}


def test_manager_token_in_tool_usage_is_not_generic_management(runtime):
    jd=JDExtractor(runtime).extract(text_document('3 years experience using a package Manager.'),document_id='tool',input_context='REQUIREMENTS')
    assert not any(m.entity_type=='ROLE' and m.canonical_name=='Manager' for m in jd.mentions)


def test_undated_specialized_management_role_claim_is_not_scored_zero(runtime):
    _,matched,scored=evaluate(runtime,'Summary\nEngineering Manager')
    assert matched.requirement_matches[0].status=='PARTIAL'
    with localcontext() as context:
        context.prec=34
        assert scored.requirement_scores[0].score==Decimal(3)/Decimal(36)
    assert scored.requirement_scores[0].inputs['assumed_duration_months']=='3'


def test_project_management_title_does_not_supply_professional_years(runtime):
    _,matched,scored=evaluate(runtime,'Projects\nProject Manager at Example\n01/2020 - 12/2022')
    assert next(d for d in matched.audit.values() if d.temporal).temporal.known_months==0
    assert matched.requirement_matches[0].status=='MISSING'
    assert scored.requirement_scores[0].score==0

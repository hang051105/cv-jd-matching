"""Local text -> JD/CV -> matching; source binding is not CV verification."""
import asyncio
from datetime import date
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from app.services.document_parser.text_parser import parse_text
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.4.json')))


@pytest.mark.parametrize('dated',[True,False])
def test_separate_source_owners_do_not_bypass_cv_date_evidence(runtime,dated):
    source='Requirements:\n2 years Python and 3 years as Business Analyst'
    jd=JDExtractor(runtime).extract(parse_text(source).document,document_id='jd')
    reviews=[r for r in jd.review_items if r.message.startswith('SKILL_DURATION_BOUND:')]
    assert len(reviews)==1 and not reviews[0].mandatory
    assert reviews[0].details['binding_proof']['cv_evidence_verified'] is False
    cvsource='Experience\nBusiness Analyst at Example\n'+('01/2020 - 12/2022\n' if dated else '')+'Used Python for data analysis.'
    cv=CVExtractor(runtime).extract(parse_text(cvsource).document,document_id='cv')
    result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    assert len(result.requirement_matches)==2
    assert {r.status for r in result.requirement_matches}==({'SATISFIED'} if dated else {'PARTIAL'})
    if not dated:assert all(f.start_date is None and f.end_date is None for f in cv.employments)
    for m in jd.mentions:
        assert source[m.evidence.start:m.evidence.end]==m.surface


@pytest.mark.parametrize('manager_dates',['01/2020 - 12/2021',None])
def test_within_policy_accepts_separate_jobs_but_still_requires_dates(runtime,manager_dates):
    source='Requirements:\n5 years Python, of which 2 years management experience.'
    jd=JDExtractor(runtime).extract(parse_text(source).document,document_id='within-jd')
    review=next(r for r in jd.review_items if r.message.startswith('SKILL_DURATION_BOUND:'))
    assert not review.mandatory
    assert review.details['binding_proof']['same_employment_required'] is False
    cvsource=('Experience\nSoftware Engineer at Example\n01/2010 - 12/2014\nUsed Python for data analysis.\n'
              'Project Manager at Other\n'+((manager_dates+'\n') if manager_dates else ''))
    cv=CVExtractor(runtime).extract(parse_text(cvsource).document,document_id='within-cv')
    result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    assert len(result.requirement_matches)==2
    assert [m.status for m in result.requirement_matches].count('SATISFIED')==(2 if manager_dates else 1)
    if not manager_dates:assert any(m.status=='PARTIAL' for m in result.requirement_matches)
    score=ScoringEngine().score(result,ScoringConfig(),config_version='within-independent-policy',jd_metadata=jd)
    assert sum(s.score==1 for s in score.requirement_scores)==(2 if manager_dates else 1)
    if not manager_dates:assert any(s.inputs.get('assumed_duration_months')=='3' for s in score.requirement_scores)


def test_three_independent_thresholds_can_use_three_dated_jobs(runtime):
    source='Requirements:\n5 years Python, of which 2 years management experience and 1 year SQL'
    jd=JDExtractor(runtime).extract(parse_text(source).document,document_id='three-thresholds')
    review=next(r for r in jd.review_items if r.message.startswith('SKILL_DURATION_BOUND:'))
    assert not review.mandatory and len(review.details['binding_proof']['bindings'])==3
    cvsource=('Experience\nSoftware Engineer at A\n01/2010 - 12/2014\nUsed Python for data analysis.\n'
              'Project Manager at B\n01/2016 - 12/2017\n'
              'Software Engineer at C\n01/2020 - 12/2020\nUsed SQL for database queries.')
    cv=CVExtractor(runtime).extract(parse_text(cvsource).document,document_id='three-jobs')
    result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    def leaves(nodes):
        return [leaf for node in nodes for leaf in (leaves(node.children) if node.children else [node])]
    # The extractor groups same-category atoms; verify all three atomic
    # conditions and the enclosing groups, independent of presentation layout.
    assert len(leaves(result.requirement_matches))==3
    assert all(m.status=='SATISFIED' for m in leaves(result.requirement_matches))
    assert all(m.status=='SATISFIED' for m in result.requirement_matches)
    score=ScoringEngine().score(result,ScoringConfig(),config_version='independent-multiple-thresholds',jd_metadata=jd)
    assert len(leaves(score.requirement_scores))==3
    assert all(s.score==1 for s in leaves(score.requirement_scores))
    assert all(s.score==1 for s in score.requirement_scores)

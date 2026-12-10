"""V3 policy: continuous zero-at-threshold semantic factor, capped at 25%."""
from decimal import Decimal
import pytest
from app.domain.scoring import ScoringConfig
from app.services.scoring.requirement_scorer import score_atom
from app.services.scoring.semantic import semantic_similarity_to_factor
from tests.unit.scoring.conftest import atomic


@pytest.mark.parametrize('similarity,expected', [('.649','0'),('.650','.60'),
    ('.651','0.6007142857142857142857142857'),('1','.85')])
def test_threshold_factor_and_no_new_parameters(similarity,expected):
    actual=semantic_similarity_to_factor(similarity,'.65','.60','.85')
    assert actual==Decimal(expected)


@pytest.mark.parametrize('custom',[False,True])
def test_ordinary_and_custom_numeric_semantic_share_formula_with_explicit_metadata(custom):
    match,audit,_=atomic(authority='SEMANTIC',assertion='STATED',status='PARTIAL')
    audit.semantic_similarity=.651;audit.semantic_threshold=.65;audit.semantic_model='synthetic-no-inference'
    if custom:audit.atom.resolution_status='RECRUITER_CONFIRMED_CUSTOM'
    result=score_atom(match,audit,ScoringConfig(),path='root')
    factor=semantic_similarity_to_factor('.651','.65','0','.25')
    assert result.concept_factor==factor
    assert result.score==factor*Decimal('.85')
    assert result.inputs['semantic_policy']=='THRESHOLDED_COSINE_EVIDENCE_V3'
    assert result.inputs['semantic_minimum_factor']=='0'
    assert result.inputs['semantic_maximum_factor']=='0.25'
    if custom:assert result.inputs['custom_policy']=='THRESHOLDED_COSINE_V3'


@pytest.mark.parametrize('relation,expected',[('SAME_GROUP','.25'),('RELATED_TO','.5'),('PARENT_OF','.5')])
def test_tier_two_user_selected_caps(relation,expected):
    match,audit,_=atomic(authority='GROUP',assertion='USED',status='PARTIAL')
    audit.taxonomy_relation_type=relation
    result=score_atom(match,audit,ScoringConfig(),path='root')
    assert result.score==Decimal(expected)


@pytest.mark.parametrize('threshold',[.35,.65,.86])
@pytest.mark.parametrize('offset',[0,.25,.5,1])
def test_semantic_stays_between_zero_and_same_group_cap(threshold,offset):
    match,audit,_=atomic(authority='SEMANTIC',assertion='USED',status='PARTIAL')
    audit.semantic_threshold=threshold
    audit.semantic_similarity=threshold+(1-threshold)*offset
    result=score_atom(match,audit,ScoringConfig(),path='root')
    assert Decimal(0)<=result.score<=Decimal('.25')
    if offset==0:assert result.score==0
    if offset==1:assert result.score==Decimal('.25')

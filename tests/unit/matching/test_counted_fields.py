"""User policy: a locally USED JD example proves one, not several, fields."""
from datetime import date
from decimal import Decimal
import pytest
from tests.unit.jd_extractor.conftest import taxonomy,extract
from app.domain.candidate import CVExtractionResult,EmploymentFact
from app.domain.entity import CandidateMention
from app.domain.entity import NormalizationMethod
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from app.services.jobs.review_validation import validate_scoring_requirements


SOURCE='At least 2 of these areas: Cloud Computing (AWS, GCP), Python (FastAPI), SQL'


def cv_for(taxonomy,names,assertion='USED',owned=True):
    text=' '.join(names);mentions=[];position=0
    for i,name in enumerate(names):
        concept=taxonomy.lookup(name,'TECHNICAL_SKILL')
        start=text.index(name,position);position=start+len(name)
        mentions.append(CandidateMention(id='c'+str(i),surface=name,entity_type='TECHNICAL_SKILL',
            concept_id=concept['concept_id'],canonical_name=concept['canonical'],normalization_method='EXACT',
            assertion=assertion,evidence=dict(document_id='cv',text=name,start=start,end=start+len(name),section='WORK_EXPERIENCE')))
    jobs=[EmploymentFact(id='employment',employment_type='FULL_TIME',skill_mention_ids=[m.id for m in mentions],
         evidence=[dict(document_id='cv',text=text,start=0,end=len(text))])] if owned and mentions else []
    return CVExtractionResult(document_id='cv',taxonomy_version=taxonomy.version,extractor_version='test',mentions=mentions,employments=jobs)


def run(taxonomy,extract,names,assertion='USED',owned=True,source=SOURCE):
    jd=extract('Requirements:\n'+source)
    validate_scoring_requirements(jd)
    matched=MatchingEngine(taxonomy).match(jd,cv_for(taxonomy,names,assertion,owned),reference_date=date(2026,10,27))
    scored=ScoringEngine().score(matched,ScoringConfig(),config_version='field-policy',jd_metadata=jd)
    return jd,matched,scored.requirement_scores[0]


@pytest.mark.parametrize('names,expected,count',[
    (['AWS','GCP'],Decimal('.5'),1),
    (['AWS','FastAPI'],Decimal('1'),2),
    ([],Decimal('0'),0),
])
def test_usage_counts_distinct_source_fields(taxonomy,extract,names,expected,count):
    jd,matched,score=run(taxonomy,extract,names)
    assert score.score==expected
    assert score.inputs['distinct_count']==count
    assert score.inputs['count_unit']=='SOURCE_FIELD'


def test_stated_examples_are_not_usage_proof(taxonomy,extract):
    _,_,score=run(taxonomy,extract,['AWS','FastAPI'],'STATED')
    assert score.score==0 and score.inputs['distinct_count']==0


def test_direct_field_statement_keeps_existing_technical_evidence_weight(taxonomy,extract):
    _,_,score=run(taxonomy,extract,['Cloud Computing','SQL'],'STATED')
    assert score.score==Decimal('.85')


def test_used_claim_without_owner_remains_unresolved(taxonomy,extract):
    _,matched,score=run(taxonomy,extract,['AWS'],owned=False)
    assert matched.requirement_matches[0].status=='UNKNOWN'
    assert score.score is None and 'SKILL_EVIDENCE_UNRESOLVED' in score.diagnostics


def test_same_example_cannot_fill_two_fields_and_assignment_uses_alternative(taxonomy,extract):
    source='At least 2 of these areas: Cloud Computing (AWS, GCP), Python (AWS), SQL'
    _,_,one=run(taxonomy,extract,['AWS'],source=source)
    assert one.score==Decimal('.5')
    _,_,two=run(taxonomy,extract,['AWS','GCP'],source=source)
    assert two.score==1


def test_two_aliases_of_same_used_concept_do_not_double_count(taxonomy,extract):
    _,_,score=run(taxonomy,extract,['AWS','AWS'])
    assert score.score==Decimal('.5') and score.inputs['distinct_count']==1


@pytest.mark.parametrize('assertion',['LEARNING','ASPIRATIONAL','NEGATED'])
def test_non_used_examples_do_not_establish_a_field(taxonomy,extract,assertion):
    _,_,score=run(taxonomy,extract,['AWS','FastAPI'],assertion)
    assert score.score==0


def test_scorer_rejects_tampered_used_proof(taxonomy,extract):
    jd,matched,_=run(taxonomy,extract,['AWS','FastAPI'])
    detail=next(d for d in matched.audit.values() if d.count_candidates)
    detail.assertions[detail.count_candidates[0]['mention_id']]='STATED'
    with pytest.raises(ValueError,match='USED evidence'):
        ScoringEngine().score(matched,ScoringConfig(),config_version='tampered',jd_metadata=jd)


def test_scorer_rejects_repeated_group_ids(taxonomy,extract):
    jd,matched,_=run(taxonomy,extract,['AWS','FastAPI'])
    detail=next(d for d in matched.audit.values() if d.count_candidates)
    detail.count_candidates[1]['group_id']=detail.count_candidates[0]['group_id']
    with pytest.raises(ValueError,match='Repeated'):
        ScoringEngine().score(matched,ScoringConfig(),config_version='tampered',jd_metadata=jd)


def test_unreviewed_semantic_mapping_does_not_prove_field(taxonomy,extract):
    jd=extract('Requirements:\n'+SOURCE)
    cv=cv_for(taxonomy,['AWS'])
    cv.mentions[0].normalization_method=NormalizationMethod.SEMANTIC
    cv.mentions[0].normalization_score=.95
    matched=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,27))
    scored=ScoringEngine().score(matched,ScoringConfig(),config_version='field-policy',jd_metadata=jd)
    assert matched.requirement_matches[0].status=='UNKNOWN'
    assert scored.requirement_scores[0].score is None

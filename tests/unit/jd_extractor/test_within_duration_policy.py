"""User policy: thresholds in 'of which' are evaluated independently."""
import pytest


@pytest.mark.parametrize('connector',['trong đó','of which','including'])
def test_known_scopes_in_within_source_use_independent_threshold_policy(extract,connector):
    result=extract('Requirements:\n5 years Python, '+connector+' 2 years as Business Analyst')
    review=next(r for r in result.review_items if r.message.startswith('SKILL_DURATION_BOUND:'))
    assert not review.mandatory
    assert review.details['binding_proof']['policy']=='WITHIN_INDEPENDENT_THRESHOLDS_V1'
    assert review.details['binding_proof']['same_employment_required'] is False
    assert review.details['binding_proof']['cv_evidence_verified'] is False
    assert result.requirement_tree.type=='ALL_OF'
    assert sorted(float(a.skill_duration.value if a.skill_duration else a.experience_constraint.duration.value)
                  for a in result.requirement_atoms)==[2,5]


@pytest.mark.parametrize('source',[
    '5 years Python, of which 2 years as Nebula Engineer',
    '5 years Python or 2 years as Business Analyst',
    '5 years Python and SQL, of which 2 years as Business Analyst',
    '5 years Python, of which 2 months as Business Analyst',
])
def test_within_policy_does_not_approve_ambiguous_mapping_or_scope(extract,source):
    result=extract('Requirements:\n'+source)
    assert any(r.mandatory for r in result.review_items)
    assert not any(r.details.get('binding_proof',{}).get('policy')=='WITHIN_INDEPENDENT_THRESHOLDS_V1'
                   for r in result.review_items if r.details.get('binding_proof'))

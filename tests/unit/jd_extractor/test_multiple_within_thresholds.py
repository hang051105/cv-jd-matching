"""More than two explicit owners under the approved independent-threshold policy."""
import pytest


@pytest.mark.parametrize('text',[
    '5 years Python, of which 2 years as Business Analyst and 1 year SQL',
    '5 years Python, including 2 years as Business Analyst, and 1 year SQL',
    '5 năm Python, trong đó 2 năm Business Analyst và 1 năm SQL',
])
def test_every_explicit_threshold_has_its_own_proof(extract,text):
    r=extract('Requirements:\n'+text)
    review=next(x for x in r.review_items if x.message.startswith('SKILL_DURATION_BOUND:'))
    assert not review.mandatory
    proof=review.details['binding_proof']
    assert proof['policy']=='WITHIN_INDEPENDENT_THRESHOLDS_V1'
    assert proof['same_employment_required'] is False
    assert len(proof['bindings'])==3
    assert len({b['quantity_start'] for b in proof['bindings']})==3
    assert len(r.requirement_atoms)==3 and r.requirement_tree.type=='ALL_OF'
    assert sorted(float(a.skill_duration.value if a.skill_duration else a.experience_constraint.duration.value)
                  for a in r.requirement_atoms)==[1,2,5]


@pytest.mark.parametrize('text',[
    '5 years Python, of which 2 years as Business Analyst or 1 year SQL',
    '5 years Python, of which 2 years as Business Analyst and SQL',
    '5 years Python, of which 2 years as Business Analyst before 1 year SQL',
    '5 years Python, of which 2 years as Nebula Engineer and 1 year SQL',
])
def test_no_policy_proof_for_unexplained_scope(extract,text):
    r=extract('Requirements:\n'+text)
    assert any(x.mandatory for x in r.review_items)
    assert not any(x.details.get('binding_proof',{}).get('policy')=='WITHIN_INDEPENDENT_THRESHOLDS_V1'
                   for x in r.review_items if x.details.get('binding_proof'))

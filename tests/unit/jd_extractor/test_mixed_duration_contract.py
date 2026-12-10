"""Source grammar contracts, not independently labelled whole-JD accuracy."""
import pytest


@pytest.mark.parametrize('text,skill_years,role_years',[
    ('2 years Python and 3 years as Business Analyst',2,3),
    ('2 years as Business Analyst and 3 years Python',3,2),
    ('2 năm Python và 3 năm Business Analyst',2,3),
])
def test_independent_role_and_skill_owners_do_not_need_binding_review(extract,text,skill_years,role_years):
    result=extract('Requirements:\n'+text)
    skill=next(a for a in result.requirement_atoms if a.skill_duration)
    role=next(a for a in result.requirement_atoms if a.experience_constraint)
    assert skill.skill_duration.value==skill_years
    assert role.experience_constraint.duration.value==role_years
    assert role.experience_constraint.role_mention_id in role.mention_ids
    reviews=[r for r in result.review_items if r.message.startswith('SKILL_DURATION_BOUND:')]
    assert len(reviews)==1 and not reviews[0].mandatory
    proof=reviews[0].details['binding_proof']
    assert proof['policy']=='INDEPENDENT_TYPED_DURATION_BINDINGS_V1'
    assert {b['entity_type'] for b in proof['bindings']}=={'ROLE','TECHNICAL_SKILL'}
    assert proof['cv_evidence_verified'] is False
    assert len({b['quantity_start'] for b in proof['bindings']})==2
    assert result.requirement_tree.type=='ALL_OF'


@pytest.mark.parametrize('text',[
    '2 years Python or 3 years as Business Analyst',
    '2 years Python and Business Analyst',
    '2 years Python and SQL and 3 years as Business Analyst',
    '2 years Python followed by 3 years as Business Analyst',
    '2 years Python and 3 months as Business Analyst',
])
def test_uncertain_shared_or_mixed_units_still_need_review(extract,text):
    result=extract('Requirements:\n'+text)
    reviews=[r for r in result.review_items if r.message.startswith('SKILL_DURATION_BOUND:')]
    assert reviews and any(r.mandatory for r in reviews)


def test_unknown_role_is_not_approved_by_source_binding(extract):
    result=extract('Requirements:\n2 years Python and 3 years as Nebula Engineer')
    assert any(r.mandatory for r in result.review_items)
    assert not any(r.details.get('binding_proof',{}).get('policy')=='INDEPENDENT_TYPED_DURATION_BINDINGS_V1'
                   for r in result.review_items if r.details.get('binding_proof'))

"""A grammatical role cue supplies type, not taxonomy equivalence."""
import pytest
from app.services.role_spans import role_spans


@pytest.mark.parametrize('text',[
    '2 năm kinh nghiệm ở vai trò Lead/Tech Lead',
    '2 năm kinh nghiệm tại vị trí Lead/Tech Lead',
    '2 years experience in the role: Lead/Tech Lead',
])
def test_explicit_role_cue_keeps_lead_and_separate_titles(extract,text):
    r=extract('Requirements:\n'+text)
    roles=[m for m in r.mentions if m.entity_type=='ROLE']
    assert {m.surface for m in roles}=={'Lead','Tech Lead'}
    assert not any(m.entity_type=='TECHNICAL_SKILL' and 'Lead' in m.surface for m in r.mentions)
    scoped=[a for a in r.requirement_atoms if a.experience_constraint]
    assert len(scoped)==2
    assert {a.experience_constraint.role_mention_id for a in scoped}=={m.id for m in roles}
    assert all(a.experience_constraint.duration.value==2 for a in scoped)
    assert all(a.unsupported_scope=='ROLE_SPECIALIZATION_REQUIRES_SCOPE_REVIEW' for a in scoped)
    assert r.requirement_tree.type=='ANY_OF'


@pytest.mark.parametrize('text',[
    'Lead generation using Python',
    'Ability to lead teams',
    'Lead the team to deliver software',
])
def test_lead_action_is_not_a_bare_role(text):
    assert not any(text[a:b]=='Lead' or text[a:b]=='lead' for a,b in role_spans(text))

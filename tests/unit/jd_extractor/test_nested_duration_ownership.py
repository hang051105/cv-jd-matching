"""Preserve both local amounts; these are grammar contracts, not corpus gold."""
import pytest


@pytest.mark.parametrize('text',[
    'Có tối thiểu 5 năm kinh nghiệm trong lĩnh vực Python, trong đó ít nhất 2 năm kinh nghiệm ở vai trò Lead/Tech Lead.',
    'Có tối thiểu 5 năm kinh nghiệm với Python, trong đó ít nhất 2 năm kinh nghiệm ở vai trò Lead/Tech Lead.',
])
def test_nested_amounts_keep_separate_skill_and_role_owners(extract,text):
    r=extract('Requirements:\n'+text)
    skills=[a for a in r.requirement_atoms if a.skill_duration]
    assert len(skills)==1 and skills[0].skill_duration.value==5
    assert skills[0].skill_duration.comparator=='GTE'
    mentions={m.id:m for m in r.mentions}
    assert [mentions[mid].surface for mid in skills[0].mention_ids]==['Python']
    roles=[a for a in r.requirement_atoms if a.experience_constraint]
    assert len(roles)==2 and all(a.experience_constraint.duration.value==2 for a in roles)
    # A local binding is not proof of the nested temporal relationship.
    assert any(x.mandatory for x in r.review_items)


def test_unknown_field_is_not_relabelled_as_a_known_skill(extract):
    r=extract('Requirements:\n5 năm kinh nghiệm trong lĩnh vực NebulaForge, trong đó 2 năm Business Analyst.')
    assert not any(a.skill_duration for a in r.requirement_atoms)
    assert any(x.mandatory for x in r.review_items)


def test_field_bridge_never_crosses_independent_object(extract):
    r=extract('Requirements:\n5 năm kinh nghiệm trong lĩnh vực ngân hàng với Python.')
    assert not any(a.skill_duration for a in r.requirement_atoms)

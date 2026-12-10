"""Recognition of a named argument does not assert the whole capability."""
import pytest


@pytest.mark.parametrize('source',[
    'Có khả năng thiết kế hệ thống sử dụng Python.',
    'Ability to build services using Python.',
])
def test_single_named_technical_object_becomes_the_scoring_criterion(extract,source):
    jd=extract('Requirements:\n'+source)
    tech=next(m for m in jd.mentions if m.surface=='Python')
    assert tech.concept_id and tech.evidence.text=='Python'
    assert 'CAPABILITY_ARGUMENT' not in tech.detection_reasons
    assert any(tech.id in a.mention_ids for a in jd.requirement_atoms)
    assert not any(m.entity_type=='CAPABILITY' for m in jd.mentions)



def test_ordinary_technology_requirement_remains_a_scoring_atom(extract):
    jd=extract('Requirements:\nThành thạo Python.')
    tech=next(m for m in jd.mentions if m.surface=='Python')
    assert any(tech.id in a.mention_ids for a in jd.requirement_atoms)


def test_role_names_inside_capabilities_are_not_technical_arguments(extract):
    jd=extract('Requirements:\nCó tư duy Business Analyst, logic hệ thống và Automation.')
    assert [(m.surface,m.entity_type) for m in jd.mentions]==[
        ('tư duy Business Analyst','CAPABILITY'),('logic hệ thống','CAPABILITY'),('Automation','TECHNICAL_SKILL')]

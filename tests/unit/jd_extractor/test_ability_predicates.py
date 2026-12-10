"""The same explicit ability grammar works in Vietnamese and English."""
import pytest
from app.services.jd_extractor.open_world import slots


@pytest.mark.parametrize('source,body',[
    ('Ability to influence stakeholders.','influence stakeholders'),
    ('Able to troubleshoot unfamiliar systems.','troubleshoot unfamiliar systems'),
    ('Có khả năng xử lý tình huống mới.','xử lý tình huống mới'),
])
def test_unknown_ability_predicate_has_source_owned_capability(source,body):
    result=slots(source)
    assert len(result)==1
    assert source[result[0].start:result[0].end]==body
    assert result[0].kind=='CAPABILITY'


def test_known_english_skill_is_not_replaced_by_unknown_whole_phrase():
    source='Ability to communicate effectively.'
    start=source.index('communicate')
    assert slots(source,[(start,start+len('communicate'))])==[]


def test_english_unknown_capability_reaches_final_extraction(extract):
    source='Ability to influence stakeholders.'
    jd=extract('Requirements:\n'+source)
    assert any(m.surface=='influence stakeholders' and m.entity_type=='CAPABILITY' for m in jd.mentions)
    assert any(a.qualifier=='GENERIC_CAPABILITY' for a in jd.requirement_atoms)


def test_coordinated_actions_do_not_become_technology_names(extract):
    jd=extract('Requirements:\nAbility to document and troubleshoot errors.')
    assert any(m.surface=='document and troubleshoot errors' and m.entity_type=='CAPABILITY' for m in jd.mentions)
    assert not any(m.entity_type=='TECHNICAL_SKILL' for m in jd.mentions)


def test_alternative_actions_preserve_or_with_capability_types(extract):
    jd=extract('Requirements:\nAbility to influence stakeholders or coordinate suppliers.')
    assert [m.entity_type for m in jd.mentions]==['CAPABILITY','CAPABILITY']
    assert jd.requirement_clauses[0].expression.type=='ANY_OF'


def test_known_argument_does_not_turn_its_unknown_action_into_a_tool(extract):
    jd=extract('Requirements:\nAbility to document and troubleshoot SQL errors.')
    assert not any(m.surface=='document' and m.entity_type=='TECHNICAL_SKILL' for m in jd.mentions)
    assert any(m.surface=='SQL' and m.concept_id for m in jd.mentions)
    assert not any(m.entity_type=='CAPABILITY' and 'document and troubleshoot' in m.surface for m in jd.mentions)
    assert any(m.id in a.mention_ids for m in jd.mentions if m.surface=='SQL' for a in jd.requirement_atoms)

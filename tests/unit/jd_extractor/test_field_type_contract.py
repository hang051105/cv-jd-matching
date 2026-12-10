"""Field/domain is not sufficient evidence for a business-industry type."""
import pytest


@pytest.mark.parametrize('source',[
    'Có 2 năm kinh nghiệm trong lĩnh vực NebulaForge.',
    '2 years experience in the field of NebulaForge.',
    '2 years experience in NebulaForge field.',
    '2 years experience in the domain of NebulaForge.',
    '2 years experience in NebulaForge domain.',
])
def test_unknown_field_is_not_forced_into_industry_or_technical_type(extract,source):
    jd=extract('Requirements:\n'+source)
    assert not any('NebulaForge' in m.surface and m.entity_type in ('INDUSTRY','TECHNICAL_SKILL') for m in jd.mentions)
    assert any('NebulaForge' in str(r.details) and r.mandatory for r in jd.review_items)
    assert any(a.experience_constraint and a.experience_constraint.duration.value==2
               and a.unsupported_scope for a in jd.requirement_atoms)


def test_explicit_unknown_industry_keeps_its_declared_type(extract):
    jd=extract('Requirements:\n2 years experience in Nebula industry.')
    assert any(m.entity_type=='INDUSTRY' and 'Nebula' in m.surface for m in jd.mentions)


def test_known_industry_in_a_field_context_is_not_untyped(extract):
    jd=extract('Requirements:\nCó 2 năm kinh nghiệm trong lĩnh vực Tài chính.')
    assert any(m.surface=='Tài chính' and m.entity_type=='INDUSTRY' and m.concept_id for m in jd.mentions)


def test_known_technical_field_keeps_its_type(extract):
    jd=extract('Requirements:\nCó 2 năm kinh nghiệm trong lĩnh vực Python.')
    assert any(m.surface=='Python' and m.entity_type=='TECHNICAL_SKILL' and m.concept_id for m in jd.mentions)


def test_academic_nganh_is_not_reinterpreted_as_business_industry(extract):
    jd=extract('Requirements:\nTốt nghiệp Đại học chuyên ngành Nebula.')
    assert not any(m.entity_type=='INDUSTRY' and 'Nebula' in m.surface for m in jd.mentions)


def test_explicit_industry_namespace_is_not_replaced_by_technology_homonym(extract):
    jd=extract('Requirements:\n2 years experience in Cloud Computing industry.')
    assert any(m.surface=='Cloud Computing' and m.entity_type=='INDUSTRY' for m in jd.mentions)
    assert not any(m.surface=='Cloud Computing' and m.entity_type=='TECHNICAL_SKILL' for m in jd.mentions)

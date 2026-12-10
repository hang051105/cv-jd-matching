"""Typed role-duration grammar; no global BA or seniority aliases."""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor


@pytest.fixture(scope='module')
def extract():
    engine=JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.5.json'))))
    return lambda t:engine.extract(text_document(t),document_id='role-acronym',input_context='REQUIREMENTS')


@pytest.mark.parametrize('text',[
    '3–5 năm kinh nghiệm BA.',
    '3–5 years BA experience.',
])
def test_professional_duration_supplies_role_context_without_skill_invention(extract,text):
    r=extract(text)
    role=next(m for m in r.mentions if m.surface=='BA')
    assert role.entity_type=='ROLE' and role.canonical_name=='Business Analyst'
    atom=next(a for a in r.requirement_atoms if a.experience_constraint)
    assert atom.experience_constraint.role_mention_id==role.id
    assert atom.experience_constraint.duration.value==3
    assert atom.experience_constraint.duration.upper_value==5
    assert not any(a.skill_duration for a in r.requirement_atoms)


def test_seniority_and_shared_base_keep_two_role_choices(extract):
    source='5 năm kinh nghiệm BA, trong đó 2 năm ở vị trí Senior/Lead BA.'
    r=extract(source)
    names={m.canonical_name for m in r.mentions if m.entity_type=='ROLE'}
    assert {'Business Analyst','Senior Business Analyst','Lead Business Analyst'}<=names
    assert not any(m.entity_type=='TECHNICAL_SKILL' and m.surface in ['BA','Senior','Lead'] for m in r.mentions)
    scoped=[a for a in r.requirement_atoms if a.experience_constraint]
    assert sorted(float(a.experience_constraint.duration.value) for a in scoped)==[2,2,5]
    for m in r.mentions:
        assert source[m.evidence.start:m.evidence.end]==m.surface
    senior=next(m for m in r.mentions if m.canonical_name=='Senior Business Analyst')
    assert senior.detection_metadata['source_role_head']=='BA'


@pytest.mark.parametrize('text',[
    'BA degree required.',
    'Bachelor of Arts (BA) degree.',
    '3 years experience using AD.',
    '3 years PM experience.',
])
def test_education_technical_context_and_ambiguous_initials_are_not_guessed(extract,text):
    r=extract(text)
    assert not any(m.entity_type=='ROLE' and m.canonical_name=='Business Analyst' for m in r.mentions)

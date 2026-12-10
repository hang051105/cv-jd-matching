"""User-approved generic Lead policy applies to explicit role-duration grammar."""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor


@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.4.json'))))


@pytest.mark.parametrize('text',[
    '2 năm kinh nghiệm ở vai trò Lead.',
    '2 years as a Lead.',
    '2 years experience in the role: Lead.',
])
def test_explicit_bare_lead_means_generic_manager(engine,text):
    r=engine.extract(text_document(text),document_id='lead-policy',input_context='REQUIREMENTS')
    role=next(m for m in r.mentions if m.surface=='Lead')
    assert role.entity_type=='ROLE' and role.canonical_name=='Manager'
    assert role.detection_metadata['scope_kind']=='GENERIC_MANAGEMENT'
    atom=next(a for a in r.requirement_atoms if a.experience_constraint)
    assert atom.experience_constraint.duration.value==2
    assert atom.experience_constraint.role_mention_id==role.id
    assert atom.unsupported_scope is None


@pytest.mark.parametrize('text',[
    'Ability to lead teams.',
    'Experience with lead generation using Python.',
    '2 years as Lead Developer.',
    '2 years as Tech Lead.',
])
def test_lead_action_or_specialized_title_is_not_generic_manager(engine,text):
    r=engine.extract(text_document(text),document_id='lead-negative',input_context='REQUIREMENTS')
    assert not any(m.canonical_name=='Manager' for m in r.mentions)

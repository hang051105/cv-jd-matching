"""Real frozen exception sources and independent numeric controls (FULL-01)."""
import asyncio
from tests.campaign_fixtures import CURRENT_TAXONOMY, source_input
import pytest
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor.constraints import duration_matches, numeric_duration

@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(CURRENT_TAXONOMY)))

@pytest.mark.parametrize('source_id',[
 'tinix-1cc1bf1e803654216c067521','rjdb-47d2ae4ce4d2c6cec4da8c45',
 'rjdb-85555b9cd9c44b2b17b74efe','rjdb-11a034588f20349fac3edd9b','rjdb-a83a36402ed31a676499d214'])
def test_full01_real_source_no_crash(engine, source_id):
    row=source_input('test_jd_duration_exceptions',source_id)
    result=engine.extract(text_document(row['text']),document_id=source_id,input_context=row['input_context'])
    assert result.requirement_atoms
    assert result.model_dump_json()

@pytest.mark.parametrize('text',['Tuổi: 25-30 - 3 năm kinh nghiệm','Engineer 004352\n- 3 years experience'])
def test_full01_age_and_role_code_do_not_become_duration(text):
    values=[numeric_duration(m,'years') for m in duration_matches(text)]
    assert [(c.value,c.upper_value) for c in values]==[(3,None)]

def test_full01_reversed_range_preserves_other_skills(engine):
    result=engine.extract(text_document('Requirements\n5-3 years experience.\nPython'),document_id='bad-range',input_context='REQUIREMENTS')
    assert any(m.surface=='Python' for m in result.mentions)
    assert any(r.message.startswith('INVALID_SOURCE_DURATION:') and r.mandatory for r in result.review_items)
    assert not any(a.experience_constraint for a in result.requirement_atoms)

def test_full01_valid_upper_retained(engine):
    result=engine.extract(text_document('Requirements\n3-5 years experience'),document_id='range')
    constraints=[a.experience_constraint.duration for a in result.requirement_atoms if a.experience_constraint]
    assert [(c.value,c.upper_value,c.comparator) for c in constraints]==[(3,5,'BETWEEN')]

def test_full01_flattened_age_field_keeps_experience(engine):
    result=engine.extract(text_document('Tuổi: 25-30 - 3 năm kinh nghiệm. Python'),document_id='age-scope',input_context='REQUIREMENTS')
    constraints=[a.experience_constraint.duration for a in result.requirement_atoms if a.experience_constraint]
    assert [(c.value,c.upper_value) for c in constraints]==[(3,None)]
    assert any(m.surface=='Python' for m in result.mentions)
    assert any(r.message.startswith('NON_SCORING_METADATA:') and '25-30' in r.details['evidence']['text'] for r in result.review_items)

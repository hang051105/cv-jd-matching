import asyncio,json
from pathlib import Path
from tests.campaign_fixtures import CURRENT_TAXONOMY, source_input, historical_release
import pytest
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(CURRENT_TAXONOMY)))

def run(engine,text):
    return engine.extract(text_document(text),document_id='vocab-regression',input_context='REQUIREMENTS')

@pytest.mark.parametrize('expansion,canonical,kind',[('data analytics','Data Analytics','TECHNICAL_SKILL'),('Digital Agency','Digital Agency','INDUSTRY')])
def test_full05_local_definition_overrides_resolved_dictionary(engine,expansion,canonical,kind):
    value=run(engine,f'Experience in {expansion} (DA).')
    local=next(m for m in value.mentions if m.surface=='DA')
    assert (local.canonical_name,local.entity_type)==(canonical,kind)
    assert 'LOCAL_ACRONYM_DEFINITION' in local.detection_reasons
    assert local.evidence.text=='DA'

def test_full05_local_definition_does_not_leak(engine):
    value=run(engine,'Experience in data analytics (DA). Experience in Digital Agency (DA).')
    assert [(m.canonical_name,m.entity_type) for m in value.mentions if m.surface=='DA']==[('Data Analytics','TECHNICAL_SKILL'),('Digital Agency','INDUSTRY')]

@pytest.mark.parametrize('filler',['v.v.','etc.','...'])
def test_full06_list_terminators_are_not_skills(engine,filler):
    value=run(engine,f'Thành thạo Java, Python, {filler}')
    assert {m.surface for m in value.mentions}=={'Java','Python'}
    assert all(filler not in m.surface for m in value.mentions)

def test_full06_soft_skill_purpose_keeps_owner_and_evidence(engine):
    text='Strong communication skills to liaise with technical teams and business users.'
    value=run(engine,text)
    assert [m.canonical_name for m in value.mentions]==['Giao tiếp']
    assert any('business users' in e.text for c in value.requirement_clauses for e in c.evidence)

def test_full06_purpose_does_not_remove_independent_skill(engine):
    value=run(engine,'Strong communication skills to liaise with users and proficiency in Python.')
    assert {'Giao tiếp','Python'}<={m.canonical_name for m in value.mentions}

def test_full06_url_product_survives(engine):
    value=run(engine,'Knowledge of Figma, usertesting.com and Sketch.')
    assert {'Figma','usertesting.com','Sketch'}<={m.surface for m in value.mentions}

@pytest.mark.parametrize('source_id',['vietjobs-0be829a91c49d951f77df321','vietjobs-a76a4abd05906a7f4e32fc7c'])
def test_full05_full06_frozen_source_regression(engine,source_id):
    source=source_input('test_jd_local_definitions_list_terms',source_id)
    value=engine.extract(text_document(source['text']),document_id=source_id,input_context=source['input_context'])
    assert not {'v.v','business users','execution','vendor coordination'}&{m.surface for m in value.mentions}
    assert not any(m.surface=='DA' and m.canonical_name=='Digital Agency' for m in value.mentions)
    assert {'Python','Java'}<={m.surface for m in value.mentions} if source_id.endswith('fc7c') else any(m.canonical_name=='Data Analytics' for m in value.mentions)

# Explicit historical negative control for the bilingual alias migration only.
@pytest.fixture(scope='module')
def baseline_engine():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.0.json'))))


@pytest.fixture(scope='module')
def candidate_engine():
    path=CURRENT_TAXONOMY
    return JDExtractor(asyncio.run(taxonomy_from(path)))

@pytest.mark.parametrize('source_id',['it_job_posting-0060c0d8cbd789347fbaec19','vietjobs-300da6477832efa07fcb2e56'])
def test_full09_bilingual_major_alias_frozen_sources(baseline_engine,candidate_engine,source_id):
    source=source_input('test_jd_local_definitions_list_terms',source_id)
    before=run(baseline_engine,source['text']);after=run(candidate_engine,source['text'])
    assert any(m.surface.casefold()=='information technology' and not m.concept_id for m in before.mentions)
    assert any(m.surface.casefold()=='information technology' and m.entity_type=='MAJOR' and m.canonical_name=='Công nghệ thông tin' for m in after.mentions)

def test_full09_major_alias_does_not_turn_industry_or_prose_into_major(candidate_engine):
    for text in ['Experience in the Information Technology industry.','Information technology services and Python.']:
        value=run(candidate_engine,text)
        assert not any(m.entity_type=='MAJOR' for m in value.mentions)

def test_full09_candidate_preserves_ids_and_has_no_global_da_alias():
    from data_pipeline.taxonomy_release_validation import validate_artifact
    base=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.0.json').read_text(encoding='utf8'))
    candidate=historical_release('4.3.0')
    validate_artifact(candidate)
    assert [c['concept_id'] for c in candidate['concepts']]==[c['concept_id'] for c in base['concepts']]
    assert candidate['alias_count']==base['alias_count']+1
    analytics=next(c for c in candidate['concepts'] if c['canonical']=='Data Analytics')
    assert 'da' not in {a.casefold() for a in analytics['aliases']}

def test_full03_explicit_role_list_acronym_is_local_role(engine):
    value=run(engine,'Từ 2 năm kinh nghiệm tại các vị trí: System Engineer/SRE hoặc Devops engineer.')
    sre=next(m for m in value.mentions if m.surface=='SRE')
    assert sre.entity_type=='ROLE' and sre.canonical_name=='Site Reliability Engineer'
    control=run(engine,'Technical Skills: SRE, Python.')
    assert not any(m.entity_type=='ROLE' and m.surface=='SRE' for m in control.mentions)

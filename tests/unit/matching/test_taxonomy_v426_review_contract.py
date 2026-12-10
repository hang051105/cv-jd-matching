"""New concept must carry reviewed group/relations without false equivalence."""
import asyncio,json
from datetime import date
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.6.json')))


def test_new_concept_has_group_and_valid_non_equivalent_relations():
    old=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.5.json').read_text(encoding='utf8'))
    new=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.6.json').read_text(encoding='utf8'))
    before={c['concept_id']:c for c in old['concepts']};after={c['concept_id']:c for c in new['concepts']}
    assert before.keys()<=after.keys()
    fresh=[c for key,c in after.items() if key not in before]
    assert len(fresh)==1 and fresh[0]['canonical']=='Representational State Transfer (REST)'
    assert fresh[0]['group']=='SOFTWARE_ARCHITECTURE'
    assert fresh[0]['relations'] and all(e['target_concept_id'] in after and e['type']=='RELATED_TO' for e in fresh[0]['relations'])
    for key,c in before.items():
        assert c['canonical']==after[key]['canonical'] and c['entity_type']==after[key]['entity_type']
        assert c['aliases']==after[key]['aliases']


@pytest.mark.parametrize('text,surface,canonical',[
    ('Knowledge of REST.','REST','Representational State Transfer (REST)'),
    ('Experience with REST/SOAP.','REST','Representational State Transfer (REST)'),
    ('Experience with REST API.','REST API','REST API'),
    ('Java REST Assured for API testing.','REST Assured','REST Assured'),
])
def test_rest_architecture_api_and_testing_tool_stay_distinct(runtime,text,surface,canonical):
    r=JDExtractor(runtime).extract(text_document(text),document_id='rest',input_context='REQUIREMENTS')
    assert any(m.surface==surface and m.canonical_name==canonical for m in r.mentions)


def test_ordinary_rest_word_never_normalizes_to_rest_architecture(runtime):
    r=JDExtractor(runtime).extract(text_document('Collaborate with the rest of the team.'),document_id='rest-word',input_context='REQUIREMENTS')
    assert not any(m.canonical_name=='Representational State Transfer (REST)' for m in r.mentions)


def test_manager_group_and_reviewed_technical_lead_direction(runtime):
    manager=runtime.lookup('Manager','ROLE');lead=runtime.lookup('Technical Lead','ROLE')
    assert manager['group']=='ROLE_MANAGEMENT'
    assert lead['group']=='ROLE_ENGINEERING_MANAGEMENT'
    assert {'type':'PARENT_OF','target_concept_id':lead['concept_id']} in manager['relations']
    assert {'type':'SPECIALIZATION_OF','target_concept_id':manager['concept_id']} in lead['relations']
    jd=JDExtractor(runtime).extract(text_document('2 years management experience.'),document_id='manager',input_context='REQUIREMENTS')
    cv=CVExtractor(runtime).extract(text_document('Experience\nTech Lead at Example\n01/2020 - 12/2021'),document_id='lead-cv')
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    score=ScoringEngine().score(matched,ScoringConfig(),config_version='approved-technical-lead-management',jd_metadata=jd)
    assert matched.requirement_matches[0].status=='SATISFIED'
    assert score.requirement_scores[0].score==1
    assert any(m.canonical_name=='Technical Lead' for m in cv.mentions)

import json
from pathlib import Path
import pytest
from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository
from data_pipeline.taxonomy_release_validation import validate_artifact
from scripts.taxonomy_completion import clean

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'tests/fixtures/taxonomy_completion_410'

@pytest.fixture(scope='module')
def artifact():return json.loads((OUT/'reviewed-artifact.json').read_text(encoding='utf-8'))

@pytest.fixture(scope='module')
def decisions():return {r['original_term']:r for r in json.loads((OUT/'completion-decisions.json').read_text(encoding='utf-8'))}

def test_full_runtime_contract(artifact):
 rows=validate_artifact(artifact)
 TaxonomyLifecycleRepository.validate_rows(rows,review_gate=False)

def test_existing_identities_preserved_and_new_concepts_connected(artifact):
 base=json.loads((ROOT/'data/taxonomy_runtime/taxonomy_v4.0.0.json').read_text(encoding='utf-8'))
 previous={r['concept_id']:r for r in base['concepts']};current={r['concept_id']:r for r in artifact['concepts']}
 assert previous.keys()<=current.keys()
 for cid,r in previous.items():
  after=current[cid]
  assert (r['canonical'],r['entity_type'],r['group'],r.get('relations',[]))==(after['canonical'],after['entity_type'],after['group'],after.get('relations',[]))
  assert set(r['aliases'])<=set(after['aliases'])
 for cid in current.keys()-previous.keys():
  r=current[cid];assert r['group'] and r['relations']
  assert all(e['type']=='RELATED_TO' and e['target_concept_id'] in current and e['target_concept_id']!=cid for e in r['relations'])

def test_all_inputs_accounted_once_and_offsets_truthful(decisions):
 assert len(decisions)==519
 for r in decisions.values():
  assert r['reason'] and r['action'] not in {'NEEDS_FIX','COMPOSITE_REQUIREMENT'}
  assert len({c['concept_id'] for c in r['components']})==len(r['components'])
  for c in r['components']:
   if c['source_span']:
    a,b=c['source_span'];assert r['original_term'][a:b]==c['surface']

@pytest.mark.parametrize('source,expected',[
 ('C/C++',{'C','C++'}),
 ('functional and non-functional requirements',{'Functional Requirements','Non-Functional Requirements (NFR)'}),
 ('relational and non-relational databases',{'Relational Database (RDB)','NoSQL'}),
 ('Sales Force',{'Salesforce'}),
 ('base your decisions on solid data and metrics',{'Data-Driven Decision Making'}),
])
def test_semantic_decomposition_not_delimiter_mining(decisions,source,expected):
 assert {c['canonical'] for c in decisions[source]['components']}==expected

def test_constraints_and_ambiguous_coordination_preserved(decisions):
 java=decisions['Java ( version 8 or higher )']
 assert java['constraints'][0]['comparison']=='>='
 assert java['constraints'][0]['value']==8
 assert decisions['Unity3D ( iOS and/or Android )']['operator']=='AMBIGUOUS'
 assert decisions['Windows XP/Vista']['constraints'][0]['values']==['XP','Vista']

def test_no_global_ambiguous_aliases_installed(artifact):
 changes=json.loads((OUT/'changes.json').read_text(encoding='utf-8'))
 assert not {'qa','rest','xp','adf','mac','publisher','web','mobile'} & {r['surface'].lower() for r in changes if r['action']=='ADD_ALIAS'}
 assert not any(r['canonical']=='Microsoft Business Intelligence' for r in artifact['concepts'])

def test_balanced_names_not_truncated():
 assert clean('Quality Assurance (QA)')=='Quality Assurance (QA)'
 assert clean('SCRUM/Agile )')=='SCRUM/Agile'

def test_groups_cover_all_concepts(artifact):
 groups=json.loads((OUT/'group-registry.json').read_text(encoding='utf-8'))
 assert all(r['entity_type'] in groups[r['group']]['entity_types'] for r in artifact['concepts'])

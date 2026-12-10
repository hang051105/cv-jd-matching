import json
from pathlib import Path
import pytest
from data_pipeline.taxonomy_release_validation import validate_artifact
from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository

ROOT=Path(__file__).resolve().parents[3]
REVIEW=ROOT/'tests/fixtures/taxonomy_expansion_400'

@pytest.fixture(scope='module')
def artifact():return json.loads((REVIEW/'reviewed-artifact.json').read_text(encoding='utf-8'))

def test_complete_runtime_contract_and_shared_normalization(artifact):
    rows=validate_artifact(artifact)
    assert len(rows)==5084
    TaxonomyLifecycleRepository.validate_rows(rows,review_gate=False)

def test_every_new_concept_has_group_and_non_equivalence_evidence(artifact):
    old=json.loads((ROOT/'data/taxonomy_runtime/taxonomy_v3.9.0.json').read_text(encoding='utf-8'))
    ids={r['concept_id'] for r in old['concepts']}
    new=[r for r in artifact['concepts'] if r['concept_id'] not in ids]
    assert len(new)==77
    for row in new:
        assert row['group'] and row['relations']
        assert all(r['type']=='RELATED_TO' for r in row['relations'])

@pytest.mark.parametrize('canonical,alias',[
    ('Google Cloud Platform (GCP)','GCP'),('Visual Basic','VB'),
    ('HP QuickTest Professional','QTP'),('Developer Tools','DevTools'),
    ('Equivalence Partitioning','phân vùng tương đương'),
    ('Conditional Random Fields','CRF'),('Machine Learning Intern','Thực tập sinh Machine Learning'),
])
def test_reviewed_alias_has_intended_owner(artifact,canonical,alias):
    row=next(r for r in artifact['concepts'] if r['canonical']==canonical)
    assert alias.casefold() in {a.casefold() for a in row['aliases']}

def test_no_malformed_or_company_aliases(artifact):
    names={s.casefold() for r in artifact['concepts'] for s in [r['canonical'],*r['aliases']]}
    assert not names.intersection({'nextcore technologies','aicore','900ms xuống còn 250ms.',
        'phân tích yêu cầu nghiệp vụ (phỏng vấn','gpu hạn chế (nvidia jetson nano'})

def test_group_registry_covers_every_concept(artifact):
    groups=json.loads((REVIEW/'group-registry.json').read_text(encoding='utf-8'))
    for row in artifact['concepts']:
        if row['group']:assert row['entity_type'] in groups[row['group']]['entity_types']

def test_all_pending_proposals_have_explicit_decisions():
    rows=json.loads((REVIEW/'review-decisions.json').read_text(encoding='utf-8'))
    pending=[r for r in rows if r['source']=='mongo_pending']
    assert len(pending)==len({r['proposal_id'] for r in pending})==51
    assert all(r['reason'] for r in pending)
    assert {r['action'] for r in pending}=={'STAGED','REJECTED','NEEDS_FIX'}

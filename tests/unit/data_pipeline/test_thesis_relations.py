from copy import deepcopy

import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.hashing import digest
from data_pipeline.taxonomy_release_validation import validate_concepts, runtime_hash
from data_pipeline.taxonomy_release_validation import concept_id


def concept(canonical='Python'):
    return dict(concept_id=concept_id('TECHNICAL_SKILL', canonical), entity_type='TECHNICAL_SKILL',
        canonical=canonical, aliases=[], group=None)


def test_relations_preserved_and_hashed_without_changing_legacy_empty_hash():
    rows = [concept('Python'), concept('SQL')]
    old_hash = runtime_hash(rows)
    explicit_empty = deepcopy(rows)
    explicit_empty[0]['relations'] = []
    assert runtime_hash(explicit_empty) == old_hash
    rows[0]['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': rows[1]['concept_id']}]
    normalized = validate_concepts(rows)
    assert next(r for r in normalized if r['canonical'] == 'Python')['relations'] == rows[0]['relations']
    assert runtime_hash(rows) != old_hash
    rows[0]['relations'][0]['type'] = 'EQUIVALENT_TO'
    assert runtime_hash(rows) != digest(normalized)


@pytest.mark.parametrize('relation', [
    {'type': 'MADE_UP', 'target_concept_id': 'missing'},
    {'type': 'RELATED_TO', 'target_concept_id': 'missing'},
    {'type': 'RELATED_TO'},
])
def test_invalid_relations_rejected(relation):
    rows = [concept()]
    rows[0]['relations'] = [relation]
    with pytest.raises(PipelineError):
        validate_concepts(rows)


def test_release_parquet_round_trip_preserves_relations(tmp_path):
    import json
    import pyarrow as pa
    import pyarrow.parquet as pq
    from data_pipeline.hashing import file_sha256
    from data_pipeline.taxonomy_release import ERROR_KEYS, build_release
    root=tmp_path/'taxonomy_review';root.mkdir()
    rows=[concept('Python'),concept('SQL')]
    rows[0]['relations']=[dict(type='RELATED_TO',target_concept_id=rows[1]['concept_id'])]
    pq.write_table(pa.Table.from_pylist(rows),root/'taxonomy_draft.parquet')
    (root/'review_working.csv').write_text('reviewed',encoding='utf-8')
    summary=dict(status='completed',step='phase4e',taxonomy_concept_count=2,alias_count=0,
        review_working_hash=file_sha256(root/'review_working.csv'),
        output_hashes={'taxonomy_draft.parquet':file_sha256(root/'taxonomy_draft.parquet')})
    summary.update({k+'_count':0 for k in ERROR_KEYS})
    (root/'summary.json').write_text(json.dumps(summary),encoding='utf-8')
    first=build_release(tmp_path,progress=lambda *_:None)
    second=build_release(tmp_path,progress=lambda *_:None)
    artifact=json.loads((tmp_path/'taxonomy_runtime'/'taxonomy_v1.0.0.json').read_text(encoding='utf-8'))
    assert next(r for r in artifact['concepts'] if r['canonical']=='Python')['relations']==rows[0]['relations']
    assert first['runtime_hash']==second['runtime_hash']==runtime_hash(rows)

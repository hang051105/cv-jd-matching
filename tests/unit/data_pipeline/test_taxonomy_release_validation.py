import copy
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.hashing import digest, file_sha256
from data_pipeline.taxonomy_release import ERROR_KEYS, build_release, load_review
from data_pipeline.taxonomy_release_validation import concept_id, normalize_term, runtime_hash, validate_concepts, validate_transition


def concept(canonical='Python', kind='TECHNICAL_SKILL', aliases=None, group=None):
    return dict(concept_id=concept_id(kind, canonical), entity_type=kind, canonical=canonical, aliases=aliases or [], group=group)


@pytest.mark.parametrize('pair,allowed', [
    (('CERTIFICATION', 'TECHNICAL_SKILL'), True), (('CERTIFICATION', 'LANGUAGE'), True),
    (('ROLE', 'TECHNICAL_SKILL'), True), (('ROLE', 'INDUSTRY'), True),
    (('MAJOR', 'TECHNICAL_SKILL'), True), (('MAJOR', 'INDUSTRY'), True),
    (('MAJOR', 'LANGUAGE'), True), (('TECHNICAL_SKILL', 'SOFT_SKILL'), True),
    (('INDUSTRY', 'TECHNICAL_SKILL'), True), (('DEGREE', 'TECHNICAL_SKILL'), False),
    (('ROLE', 'LANGUAGE'), False), (('CERTIFICATION', 'DEGREE'), False),
])
@pytest.mark.parametrize('reverse', [False, True])
def test_cross_type_evidence_matrix(pair, allowed, reverse):
    left_kind, right_kind = reversed(pair) if reverse else pair
    left, right = concept('Source', left_kind), concept('Target', right_kind)
    left['relations'] = [dict(type='RELATED_TO', target_concept_id=right['concept_id'])]
    if allowed:
        assert len(validate_concepts([left, right])) == 2
    else:
        with pytest.raises(PipelineError, match='evidence policy'):
            validate_concepts([left, right])


@pytest.mark.parametrize('term', ['C++', 'C#', '.NET', 'Node.js', 'CI/CD', 'PL/SQL', 'OAuth 2.0'])
def test_release_normalization_preserves_punctuation(term):
    assert normalize_term('  ' + term + '  ') == term.casefold()


def test_ids_and_hash_order():
    a, b = concept(), concept('SQL')
    assert concept_id('TECHNICAL_SKILL', 'Ｐｙｔｈｏｎ') == a['concept_id']
    assert concept_id('ROLE', 'Python') != a['concept_id']
    assert b['concept_id'] != a['concept_id']
    assert runtime_hash([a, b]) == runtime_hash([b, a])
    b['aliases'] = ['Structured Query Language', 'S Q L']
    before = runtime_hash([a, b])
    b['aliases'].reverse()
    assert runtime_hash([b, a]) == before
    b['group'] = 'Database'
    assert runtime_hash([a, b]) != before


@pytest.mark.parametrize('rows', [
    [concept(), concept('PYTHON')],
    [concept(aliases=['lang']), concept('SQL', aliases=['LANG'])],
    [concept(aliases=['SQL']), concept('SQL')],
    [concept(aliases=['python'])], [concept(aliases=['x', 'X'])],
    [concept(aliases=[' '])], [concept(' Python')],
    [concept('Engineer', 'ROLE', group='UNKNOWN')],
])
def test_invalid_runtime_fails(rows):
    with pytest.raises(PipelineError):
        validate_concepts(rows)


def test_cross_type_allowed_and_role_group():
    assert len(validate_concepts([concept('Tài chính', 'INDUSTRY', ['Finance']), concept('Tài chính', 'MAJOR', ['Finance'])])) == 2
    assert validate_concepts([concept('Backend', 'ROLE', group='BACKEND')])


@pytest.mark.parametrize('canonical,group', [
    ('Team Lead', 'ROLE_TEAM_LEADERSHIP'),
    ('Systems Engineer', 'ROLE_SYSTEMS_ENGINEERING'),
])
def test_domain_unspecified_role_groups_do_not_change_corpus_routing(canonical, group):
    from data_pipeline.role_discovery import GROUPS
    validated = validate_concepts([concept(canonical, 'ROLE', group=group)])
    assert validated[0]['group'] == group
    assert group not in GROUPS


@pytest.mark.parametrize('case', ['self', 'duplicate', 'cross_type', 'cycle', 'mixed_cycle'])
def test_invalid_relation_graph_rejected(case):
    a, b = concept('A'), concept('B', 'ROLE' if case == 'cross_type' else 'TECHNICAL_SKILL')
    edge = {'type': 'EQUIVALENT_TO', 'target_concept_id': b['concept_id']}
    a['relations'] = [edge]
    if case == 'self':
        edge['target_concept_id'] = a['concept_id']
    elif case == 'duplicate':
        a['relations'].append(dict(edge))
    elif case in ('cycle', 'mixed_cycle'):
        edge['type'] = 'SPECIALIZATION_OF'
        if case == 'cycle':
            b['relations'] = [{'type': 'SPECIALIZATION_OF', 'target_concept_id': a['concept_id']}]
        else:
            a['relations'].append({'type': 'PARENT_OF', 'target_concept_id': b['concept_id']})
    with pytest.raises(PipelineError):
        validate_concepts([a, b])


def test_hierarchy_inverse_and_related_cycles_are_valid():
    a, b = concept('A'), concept('B')
    a['relations'] = [{'type': 'SPECIALIZATION_OF', 'target_concept_id': b['concept_id']}]
    b['relations'] = [{'type': 'PARENT_OF', 'target_concept_id': a['concept_id']}]
    assert len(validate_concepts([a, b])) == 2
    for row, target in ((a, b), (b, a)):
        row['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': target['concept_id']}]
    assert len(validate_concepts([a, b])) == 2


@pytest.mark.parametrize('direct', [True, False])
def test_equivalence_classes_cannot_contain_a_hierarchy_cycle(direct):
    a, b, c = concept('A'), concept('B'), concept('C')
    a['relations'] = [{'type': 'EQUIVALENT_TO', 'target_concept_id': b['concept_id']}]
    b['relations'] = [{'type': 'SPECIALIZATION_OF', 'target_concept_id': a['concept_id'] if direct else c['concept_id']}]
    if not direct:
        c['relations'] = [{'type': 'SPECIALIZATION_OF', 'target_concept_id': a['concept_id']}]
    with pytest.raises(PipelineError, match='Equivalent|cycle'):
        validate_concepts([a, b, c])


@pytest.mark.parametrize('before,after', [('DRAFT','VALIDATED'), ('VALIDATED','PUBLISHED'), ('PUBLISHED','DEPRECATED')])
def test_valid_transition(before, after):
    validate_transition(before, after)


@pytest.mark.parametrize('before,after', [('DRAFT','PUBLISHED'), ('PUBLISHED','VALIDATED'), ('DEPRECATED','PUBLISHED')])
def test_invalid_transition(before, after):
    with pytest.raises(PipelineError):
        validate_transition(before, after)


def make_review(tmp_path):
    root = tmp_path / 'taxonomy_review'
    root.mkdir()
    pq.write_table(pa.Table.from_pylist([concept(aliases=['Py'])]), root / 'taxonomy_draft.parquet')
    (root / 'review_working.csv').write_text('human review', encoding='utf-8')
    summary = dict(status='completed', step='phase4e', taxonomy_concept_count=1, alias_count=1,
                   review_working_hash=file_sha256(root / 'review_working.csv'),
                   output_hashes={'taxonomy_draft.parquet': file_sha256(root / 'taxonomy_draft.parquet')})
    summary.update({k + '_count': 0 for k in ERROR_KEYS})
    (root / 'summary.json').write_text(json.dumps(summary), encoding='utf-8')
    return root


def test_build_reproducible_immutable_and_source_integrity(tmp_path):
    root = make_review(tmp_path)
    first = build_release(tmp_path)
    assert build_release(tmp_path) == first
    assert first['runtime_hash'] == digest(first['concepts'])
    assert pq.read_table(tmp_path / 'taxonomy_runtime/taxonomy_v1.0.0.parquet').to_pylist() == first['concepts']
    artifact_path = tmp_path / 'taxonomy_runtime/taxonomy_v1.0.0.json'
    changed = copy.deepcopy(first)
    changed['source_hash'] = '0' * 64
    artifact_path.write_text(json.dumps(changed), encoding='utf-8')
    with pytest.raises(PipelineError, match='immutable'):
        build_release(tmp_path)
    with (root / 'taxonomy_draft.parquet').open('ab') as stream:
        stream.write(b'tamper')
    with pytest.raises(PipelineError, match='hash mismatch'):
        load_review(tmp_path)
    assert not (tmp_path / '.phase4f.lock').exists()

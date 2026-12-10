import csv
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.hashing import file_sha256
from data_pipeline.taxonomy_mining import HUMAN_FIELDS, REVIEW_FIELDS, write_review
from data_pipeline.taxonomy_mining_rules import normalize_term, proposal_id
from data_pipeline.taxonomy_review import run_taxonomy_review


def test_semantic_batch_replays_after_projection_failure_and_preserves_decisions(tmp_path, monkeypatch):
    import data_pipeline.taxonomy_review as module
    checkpoint = {'proposal_review': {'ordered_proposal_ids': ['a', 'b'],
        'completed_in_this_checkpoint': []}}
    (tmp_path / 'checkpoint.json').write_text(json.dumps(checkpoint), encoding='utf-8')
    record = dict(proposal_id='b', action='CONTEXTUAL_ALIGNMENT',
        status='RESOLVED_CONDITIONAL', evidence=[{'surface': 'x'}],
        semantic_reason='Explicit context', human_approved=False, completed_at='fixed')
    original = module.atomic_text
    def fail_projection(path, value):
        if Path(path).name == 'progress_ledger.csv':
            raise OSError('simulated interruption')
        return original(path, value)
    monkeypatch.setattr(module, 'atomic_text', fail_projection)
    with pytest.raises(OSError):
        module.commit_semantic_batch(tmp_path, 'batch_1', [record])
    assert (tmp_path / 'batches/batch_1.json').exists()
    monkeypatch.setattr(module, 'atomic_text', original)
    assert module.commit_semantic_batch(tmp_path, 'batch_1', [record]) == 1
    assert module.commit_semantic_batch(tmp_path, 'batch_1', [record]) == 1
    assert json.loads((tmp_path / 'checkpoint.json').read_text())['proposal_review']['next_proposal_id'] == 'a'
    with pytest.raises(PipelineError, match='immutable'):
        module.commit_semantic_batch(tmp_path, 'batch_2', [dict(record, semantic_reason='changed')])
    with (tmp_path / 'progress_ledger.csv').open(newline='', encoding='utf-8') as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1 and rows[0]['proposal_id'] == 'b'
    assert len(rows[0]['evidence_hash']) == 64
    path = tmp_path / 'batches/batch_1.json'
    path.write_text(path.read_text() + ' ', encoding='utf-8')
    with pytest.raises(PipelineError, match='hash mismatch'):
        module.commit_semantic_batch(tmp_path, 'batch_1', [record])


@pytest.mark.parametrize('status', ['REVIEWED_INSUFFICIENT_EVIDENCE', 'PARTIALLY_RESOLVED'])
def test_semantic_batch_does_not_count_reviewed_ambiguity_as_resolved(tmp_path, status):
    from data_pipeline.taxonomy_review import commit_semantic_batch
    checkpoint = {'proposal_review': {'ordered_proposal_ids': ['a', 'b'],
        'completed_in_this_checkpoint': []}}
    (tmp_path / 'checkpoint.json').write_text(json.dumps(checkpoint), encoding='utf-8')
    record = dict(proposal_id='a', action='NEEDS_SEMANTIC_VALIDATION',
        status=status, evidence=[{'surface': 'x'}],
        semantic_reason='Two plausible senses', human_approved=False)
    assert commit_semantic_batch(tmp_path, 'batch_1', [record]) == 1
    review = json.loads((tmp_path / 'checkpoint.json').read_text())['proposal_review']
    assert review['remaining_unseen'] == 1
    assert review['unresolved_count'] == 2
    assert review['reviewed_unresolved_ids'] == ['a']


@pytest.mark.parametrize('status, unresolved', [
    ('REVIEWED_INSUFFICIENT_EVIDENCE', []),
    ('PARTIALLY_RESOLVED', []),
    ('RESOLVED_CONDITIONAL', ['occurrence']),
])
def test_terminal_policy_refuses_new_pending_decisions(tmp_path, status, unresolved):
    from data_pipeline.taxonomy_review import commit_semantic_batch
    checkpoint = {'proposal_review': {'ordered_proposal_ids': ['a'],
        'completed_in_this_checkpoint': []},
        'terminal_review_policy': {'policy': 'KEEP_VERIFIED_EXCLUDE_UNSUPPORTED'}}
    path = tmp_path / 'checkpoint.json'
    path.write_text(json.dumps(checkpoint), encoding='utf-8')
    before = path.read_bytes()
    record = dict(proposal_id='a', action='CONTEXTUAL_ALIGNMENT', status=status,
        evidence=[{'surface': 'x'}], semantic_reason='Context inspected',
        unresolved_evidence_ids=unresolved, human_approved=False)
    with pytest.raises(PipelineError, match='Terminal review requires final'):
        commit_semantic_batch(tmp_path, 'batch_1', [record])
    assert path.read_bytes() == before
    assert not (tmp_path / 'batches/batch_1.json').exists()


def test_semantic_batch_refuses_incomplete_occurrence_dispositions(tmp_path):
    from data_pipeline.taxonomy_review import commit_semantic_batch
    checkpoint = {'proposal_review': {'ordered_proposal_ids': ['a'],
        'completed_in_this_checkpoint': []}}
    (tmp_path / 'checkpoint.json').write_text(json.dumps(checkpoint), encoding='utf-8')
    record = dict(proposal_id='a', action='CONTEXTUAL_ALIGNMENT', evidence=[{'surface': 'x'}],
        occurrence_decisions=[], semantic_reason='Explicit context', human_approved=False)
    with pytest.raises(PipelineError, match='Every occurrence'):
        commit_semantic_batch(tmp_path, 'batch_1', [record])
    assert not (tmp_path / 'batches/batch_1.json').exists()


def test_semantic_batch_resolution_appends_provenance_without_editing_original(tmp_path):
    import hashlib
    from data_pipeline.taxonomy_review import commit_semantic_batch
    checkpoint = {'proposal_review': {'ordered_proposal_ids': ['a'],
        'completed_in_this_checkpoint': []}}
    (tmp_path / 'checkpoint.json').write_text(json.dumps(checkpoint), encoding='utf-8')
    original = dict(proposal_id='a', action='NEEDS_SEMANTIC_VALIDATION',
        status='REVIEWED_NEEDS_CONCEPT_VALIDATION', evidence=[{'surface': 'x'}],
        semantic_reason='Need primary source', human_approved=False)
    commit_semantic_batch(tmp_path, 'batch_1', [original])
    original_bytes = (tmp_path / 'batches/batch_1.json').read_bytes()
    digest = hashlib.sha256(json.dumps(original, sort_keys=True, ensure_ascii=False,
        separators=(',', ':')).encode('utf-8')).hexdigest()
    resolved = dict(original, action='APPROVED_NEW_CONCEPT', status='RESOLVED',
        semantic_reason='Primary definition and relation confirmed', supersedes_review_sha256=digest)
    with pytest.raises(PipelineError, match='immutable'):
        commit_semantic_batch(tmp_path, 'batch_2', [dict(resolved, evidence=[{'surface': 'different'}])])
    commit_semantic_batch(tmp_path, 'batch_2', [resolved])
    assert (tmp_path / 'batches/batch_1.json').read_bytes() == original_bytes
    assert json.loads((tmp_path / 'checkpoint.json').read_text())['proposal_review']['unresolved_count'] == 0
    assert commit_semantic_batch(tmp_path, 'batch_2', [resolved]) == 0


def test_semantic_correction_requires_reason_hash_and_unchanged_evidence(tmp_path):
    import hashlib
    from data_pipeline.taxonomy_review import commit_semantic_batch
    checkpoint = {'proposal_review': {'ordered_proposal_ids': ['a'],
        'completed_in_this_checkpoint': []}}
    (tmp_path / 'checkpoint.json').write_text(json.dumps(checkpoint), encoding='utf-8')
    original = dict(proposal_id='a', action='CONTEXTUAL_ALIGNMENT', status='RESOLVED',
        evidence=[{'surface': 'Finance'}], semantic_reason='Original mapping',
        human_approved=False, target_concept_ids=['too-broad'])
    commit_semantic_batch(tmp_path, 'batch_1', [original])
    original_bytes = (tmp_path / 'batches/batch_1.json').read_bytes()
    corrected = dict(original, target_concept_ids=['precise'],
        supersedes_review_sha256=hashlib.sha256(json.dumps(original, sort_keys=True,
            ensure_ascii=False, separators=(',', ':')).encode()).hexdigest())
    for invalid in [corrected, dict(corrected, semantic_correction_reason=' '),
            dict(corrected, semantic_correction_reason='Wrong granularity',
                supersedes_review_sha256='invalid'),
            dict(corrected, semantic_correction_reason='Wrong granularity',
                evidence=[{'surface': 'Different'}])]:
        with pytest.raises(PipelineError, match='immutable'):
            commit_semantic_batch(tmp_path, 'batch_2', [invalid])
    corrected['semantic_correction_reason'] = 'Use precise Finance rather than combined Banking/Finance major.'
    commit_semantic_batch(tmp_path, 'batch_2', [corrected])
    assert (tmp_path / 'batches/batch_1.json').read_bytes() == original_bytes
    assert commit_semantic_batch(tmp_path, 'batch_2', [corrected]) == 0
    assert json.loads((tmp_path / 'checkpoint.json').read_text())['proposal_review'][
        'completed_in_this_checkpoint'][0]['target_concept_ids'] == ['precise']


def test_terminal_disposition_preserves_resolved_occurrence_and_excludes_ambiguity(tmp_path):
    import hashlib
    from data_pipeline.taxonomy_review import commit_semantic_batch, close_reviewed_semantic_cases
    checkpoint = {'proposal_review': {'ordered_proposal_ids': ['a', 'unseen'],
        'completed_in_this_checkpoint': []}}
    (tmp_path / 'checkpoint.json').write_text(json.dumps(checkpoint), encoding='utf-8')
    evidence = [dict(proposal_id='a', job_id='j', field='requirements', start=i,
        end=i+1, surface='x') for i in range(2)]
    occurrences = [dict(evidence=e, evidence_index=i, evidence_id=hashlib.sha256(
        json.dumps(e, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        disposition='CONTEXTUAL_ALIGNMENT' if i == 0 else 'UNRESOLVED',
        target_concept_ids=['known'] if i == 0 else [], reason='Explicit' if i == 0 else 'Ambiguous')
        for i, e in enumerate(evidence)]
    record = dict(proposal_id='a', action='CONTEXTUAL_ALIGNMENT', status='PARTIALLY_RESOLVED',
        evidence=evidence, occurrence_decisions=occurrences,
        unresolved_evidence_ids=[occurrences[1]['evidence_id']],
        semantic_reason='One known, one ambiguous', human_approved=False)
    commit_semantic_batch(tmp_path, 'batch_1', [record])
    original = (tmp_path / 'batches/batch_1.json').read_bytes()
    assert close_reviewed_semantic_cases(tmp_path, 'batch_2') == 1
    review = json.loads((tmp_path / 'checkpoint.json').read_text())['proposal_review']
    result = review['completed_in_this_checkpoint'][0]
    assert result['target_concept_ids'] == ['known']
    assert result['occurrence_decisions'][1]['disposition'] == 'EXCLUDE_INSUFFICIENT_EVIDENCE'
    assert not result['unresolved_evidence_ids']
    assert not review['reviewed_unresolved_ids']
    assert review['remaining_unseen'] == 1
    assert (tmp_path / 'batches/batch_1.json').read_bytes() == original


def write_workspace(path, rows, fields=REVIEW_FIELDS):
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def get_rows(data):
    with (data / 'taxonomy_review/review_working.csv').open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def save_rows(data, rows):
    write_workspace(data / 'taxonomy_review/review_working.csv', rows)


@pytest.fixture
def data(tmp_path):
    data = tmp_path / 'data'
    source = data / 'taxonomy_mining'
    source.mkdir(parents=True)
    proposals, reviews, evidence = [], [], []
    for term, kind, jobs, variants in [
        ('React', 'TECHNICAL_SKILL', ['jd1', 'jd2'], ['React', 'REACT']),
        ('ReactJS', 'TECHNICAL_SKILL', ['jd1', 'jd3'], ['ReactJS', 'React.js']),
        ('noise', 'TECHNICAL_SKILL', ['jd4'], ['noise']),
        ('Backend Developer', 'ROLE', ['jd1'], ['Backend Developer']),
    ]:
        pid = proposal_id(kind, normalize_term(term))
        proposal = {'proposal_id': pid, 'term': term, 'normalized_term': normalize_term(term), 'suggested_entity_type': kind,
                    'document_frequency': len(set(jobs)), 'occurrence_count': len(jobs),
                    'observed_variants': variants, 'review_status': 'PENDING'}
        proposals.append(proposal)
        row = {key: '' for key in REVIEW_FIELDS}
        row.update({key: proposal[key] for key in ('proposal_id', 'term', 'normalized_term', 'suggested_entity_type', 'document_frequency', 'occurrence_count')})
        reviews.append(row)
        evidence += [{'proposal_id': pid, 'job_id': job} for job in jobs]
    write_review(source / 'review.csv', reviews)
    pq.write_table(pa.Table.from_pylist(proposals), source / 'candidates.parquet')
    pq.write_table(pa.Table.from_pylist(evidence), source / 'evidence.parquet')
    manifest = {'status': 'completed', 'step': 'phase4d', 'proposal_count': len(proposals), 'evidence_count': len(evidence),
                'output_hashes': {name: file_sha256(source / name) for name in ('review.csv', 'candidates.parquet', 'evidence.parquet')}}
    (source / 'summary.json').write_text(json.dumps(manifest), encoding='utf-8')
    return data


def reviewed_rows(data):
    rows = get_rows(data)
    for row in rows:
        row['decision'] = 'ACCEPT'
        if row['term'] == 'ReactJS':
            row.update(decision='MERGE', canonical_name='React', aliases=' ReactJS | React.js | React.js | REACT ')
        if row['term'] == 'noise':
            row.update(decision='REJECT', note='Noise reviewed by user')
        if row['term'] == 'Backend Developer':
            row['group'] = 'BACKEND'
    return rows


def test_init_is_raw_independent_idempotent_and_protects_edits(data):
    source = data / 'taxonomy_mining/review.csv'
    original = source.read_bytes()
    summary = run_taxonomy_review(data)
    assert summary['status'] == 'reviewing'
    assert summary['input_proposals'] == summary['pending_count'] == 4
    working = data / 'taxonomy_review/review_working.csv'
    assert working.read_bytes() == original
    assert not (data / 'raw').exists()
    run_taxonomy_review(data)
    rows = get_rows(data)
    rows[0]['note'] = 'Human work in progress'
    save_rows(data, rows)
    edited = working.read_bytes()
    run_taxonomy_review(data)
    assert working.read_bytes() == edited
    assert source.read_bytes() == original
    assert not (data / '.phase4e.lock').exists()


def test_initial_build_is_blocked_not_completed(data):
    run_taxonomy_review(data)
    summary = run_taxonomy_review(data, build=True)
    assert summary['status'] == 'blocked'
    assert summary['pending_count'] == summary['input_proposals'] == 4
    assert summary['taxonomy_concept_count'] == 0
    assert not (data / 'taxonomy_review/taxonomy_draft.parquet').exists()
    assert set(summary['output_hashes']) == {'review_working.csv', 'REPORT.md'}


@pytest.mark.parametrize('name', ['review.csv', 'candidates.parquet', 'evidence.parquet'])
def test_input_hash_verification(data, name):
    path = data / 'taxonomy_mining' / name
    path.write_bytes(path.read_bytes() + b'changed')
    with pytest.raises(PipelineError, match='hash mismatch'):
        run_taxonomy_review(data)
    assert not (data / 'taxonomy_review/review_working.csv').exists()
    assert not (data / '.phase4e.lock').exists()


def test_manifest_status_and_stale_workspace(data):
    run_taxonomy_review(data)
    working = data / 'taxonomy_review/review_working.csv'
    original = working.read_bytes()
    manifest_path = data / 'taxonomy_mining/summary.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['status'] = 'failed'
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(PipelineError, match='Completed Phase 4D'):
        run_taxonomy_review(data)
    manifest['status'] = 'completed'
    manifest['new_run'] = True
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(PipelineError, match='stale'):
        run_taxonomy_review(data)
    assert working.read_bytes() == original


def test_success_merge_variants_frequency_audit_reorder_determinism(data):
    run_taxonomy_review(data)
    rows = reviewed_rows(data)
    save_rows(data, list(reversed(rows)))
    summary = run_taxonomy_review(data, build=True)
    assert summary['status'] == 'completed'
    assert summary['pending_count'] == summary['needs_fix_count'] == 0
    draft_path = data / 'taxonomy_review/taxonomy_draft.parquet'
    draft = pq.read_table(draft_path).to_pylist()
    assert len(draft) == 2
    react = next(row for row in draft if row['canonical'] == 'React')
    assert react['entity_type'] == 'TECHNICAL_SKILL'
    assert react['document_frequency'] == 3  # jd1 overlaps the two proposals.
    assert react['evidence_count'] == 4
    assert set(react['aliases']) == {'ReactJS', 'React.js'}
    assert len(react['source_proposal_ids']) == 2
    assert react['group'] is None
    rejected = pq.read_table(data / 'taxonomy_review/rejected_proposals.parquet').to_pylist()
    assert len(rejected) == 1 and rejected[0]['term'] == 'noise'
    assert rejected[0]['note'] == 'Noise reviewed by user'
    hashes = summary['output_hashes']
    save_rows(data, rows)
    again = run_taxonomy_review(data, build=True)
    for name in ('taxonomy_draft.parquet', 'rejected_proposals.parquet'):
        assert again['output_hashes'][name] == hashes[name]
    assert pq.read_table(draft_path).to_pylist() == draft


@pytest.mark.parametrize('mutation,counter', [
    ('missing', 'missing_proposal_count'), ('duplicate', 'duplicate_proposal_count'), ('extra', 'extra_proposal_count'),
    ('term', 'tampered_row_count'), ('normalized_term', 'tampered_row_count'),
    ('suggested_entity_type', 'tampered_row_count'), ('document_frequency', 'tampered_row_count'),
    ('occurrence_count', 'tampered_row_count'), ('proposal_id', 'extra_proposal_count'),
    ('pending', 'pending_count'), ('needs_fix', 'needs_fix_count'), ('invalid_decision', 'invalid_decision_count'),
    ('invalid_type', 'invalid_entity_type_count'), ('invalid_group', 'invalid_group_count'),
    ('reject_alias', 'invalid_reject_fields_count'),
])
def test_invalid_or_unresolved_review_blocks(data, mutation, counter):
    run_taxonomy_review(data)
    rows = reviewed_rows(data)
    if mutation == 'missing':
        rows.pop()
    elif mutation == 'duplicate':
        rows.append(dict(rows[0]))
    elif mutation == 'extra':
        rows.append({**rows[0], 'proposal_id': 'unknown'})
    elif mutation in {'term', 'normalized_term', 'suggested_entity_type', 'document_frequency', 'occurrence_count', 'proposal_id'}:
        rows[0][mutation] = 'tampered'
    elif mutation == 'pending':
        rows[0]['decision'] = ''
    elif mutation == 'needs_fix':
        rows[0]['decision'] = 'NEEDS_FIX'
    elif mutation == 'invalid_decision':
        rows[0]['decision'] = 'APPROVE'
    elif mutation == 'invalid_type':
        rows[0]['entity_type_confirmed'] = 'NEW_TYPE'
    elif mutation == 'invalid_group':
        rows[-1]['group'] = 'NEW_ROLE_GROUP'
    elif mutation == 'reject_alias':
        rows[2]['aliases'] = 'must not be used'
    save_rows(data, rows)
    summary = run_taxonomy_review(data, build=True)
    assert summary['status'] == 'blocked'
    assert summary[counter] > 0
    assert not (data / 'taxonomy_review/taxonomy_draft.parquet').exists()
    assert not (data / '.phase4e.lock').exists()


@pytest.mark.parametrize('case,counter', [
    ('missing_target', 'invalid_merge_count'), ('unknown_target', 'invalid_merge_count'),
    ('target_rejected', 'invalid_merge_count'), ('cross_type_merge', 'invalid_merge_count'),
    ('chain', 'invalid_merge_count'), ('canonical_collision', 'canonical_collision_count'),
    ('alias_collision', 'alias_collision_count'), ('alias_canonical_collision', 'alias_collision_count'),
    ('merge_group_conflict', 'invalid_group_count'),
])
def test_structuring_conflicts(data, case, counter):
    run_taxonomy_review(data)
    rows = reviewed_rows(data)
    if case == 'missing_target':
        rows[1]['canonical_name'] = ''
    elif case == 'unknown_target':
        rows[1]['canonical_name'] = 'Not present'
    elif case == 'target_rejected':
        rows[0]['decision'] = 'REJECT'
    elif case == 'cross_type_merge':
        rows[1]['entity_type_confirmed'] = 'ROLE'
    elif case == 'chain':
        rows[0].update(decision='MERGE', canonical_name='noise')
        rows[2]['decision'] = 'ACCEPT'
    elif case == 'canonical_collision':
        rows[1].update(decision='ACCEPT', canonical_name=' react ')
    elif case == 'alias_collision':
        rows[2].update(decision='ACCEPT', aliases='React.js')
    elif case == 'alias_canonical_collision':
        rows[2].update(decision='ACCEPT', aliases='React')
    else:
        rows[1]['group'] = 'Unconfirmed group'
    save_rows(data, rows)
    summary = run_taxonomy_review(data, build=True)
    assert summary['status'] == 'blocked'
    assert summary[counter] > 0


def test_cross_type_audit_and_manual_nonrole_group(data):
    run_taxonomy_review(data)
    rows = reviewed_rows(data)
    rows[-1]['canonical_name'] = 'React'
    rows[0]['group'] = 'Reviewer supplied group'
    save_rows(data, rows)
    summary = run_taxonomy_review(data, build=True)
    assert summary['status'] == 'completed'
    assert summary['cross_type_canonical_count'] == 1
    draft = pq.read_table(data / 'taxonomy_review/taxonomy_draft.parquet').to_pylist()
    assert len({row['concept_id'] for row in draft}) == 2
    assert {row['entity_type'] for row in draft} == {'ROLE', 'TECHNICAL_SKILL'}
    assert next(row for row in draft if row['entity_type'] == 'TECHNICAL_SKILL')['group'] == 'Reviewer supplied group'


def test_blocked_build_does_not_replace_completed_draft(data):
    run_taxonomy_review(data)
    rows = reviewed_rows(data)
    save_rows(data, rows)
    run_taxonomy_review(data, build=True)
    path = data / 'taxonomy_review/taxonomy_draft.parquet'
    original = path.read_bytes()
    rows[0]['decision'] = 'NEEDS_FIX'
    save_rows(data, rows)
    summary = run_taxonomy_review(data, build=True)
    assert summary['status'] == 'blocked'
    assert path.read_bytes() == original
    assert summary['output_hashes']['taxonomy_draft.parquet'] == file_sha256(path)


def test_normalization_preserves_technical_punctuation():
    assert normalize_term('  Ｃ++  C# .NET Node.js CI/CD  ') == 'c++ c# .net node.js ci/cd'


def test_lifecycle_interrupt_and_foreign_lock(data, monkeypatch):
    import data_pipeline.taxonomy_review as module
    lock = data / '.phase4e.lock'
    lock.write_text('another writer', encoding='utf-8')
    with pytest.raises(PipelineError, match='lock exists'):
        run_taxonomy_review(data)
    assert lock.read_text(encoding='utf-8') == 'another writer'
    lock.unlink()
    def interrupt(*args):
        raise KeyboardInterrupt()
    monkeypatch.setattr(module, 'verify_mining', interrupt)
    with pytest.raises(KeyboardInterrupt):
        run_taxonomy_review(data)
    assert json.loads((data / 'taxonomy_review/summary.json').read_text(encoding='utf-8'))['status'] == 'interrupted'
    assert not lock.exists()


def test_all_cli_dispatches_preserved(monkeypatch, tmp_path):
    from data_pipeline import __main__ as cli
    from data_pipeline import (role_inventory, role_rule_validation, role_title_classification, corpus_export,
                               corpus_clean_export, taxonomy_mining, taxonomy_review)
    calls = []
    functions = [
        ('inspect', cli, 'run_inspection'), ('role-inventory', role_inventory, 'run_role_inventory'),
        ('role-rule-validation', role_rule_validation, 'run_role_rule_validation'),
        ('role-classify-titles', role_title_classification, 'run_title_classification'),
        ('role-resolve-descriptions', corpus_export, 'run_description_resolution'),
        ('clean-dedup-corpus', corpus_clean_export, 'run_clean_dedup'), ('mine-taxonomy', taxonomy_mining, 'run_taxonomy_mining')]
    for command, module, function in functions:
        monkeypatch.setattr(module, function, lambda *args, label=command, **kwargs: calls.append(label))
    monkeypatch.setattr(taxonomy_review, 'run_taxonomy_review', lambda *args, build=False, **kwargs:
                        calls.append('build-taxonomy-draft' if build else 'init-taxonomy-review'))
    commands = [row[0] for row in functions] + ['init-taxonomy-review', 'build-taxonomy-draft']
    for command in commands:
        cli.main([command, '--data-dir', str(tmp_path)])
    assert calls == commands



def test_corpus_review_alignment_preserves_entity_type_and_unknown_terms():
    from data_pipeline.taxonomy_review import corpus_review_decision
    index = {('TECHNICAL_SKILL', 'python'): {'concept_id': 'py'},
             ('TECHNICAL_SKILL', 'javascript'): {'concept_id': 'js'}}
    def prop(term, kind='TECHNICAL_SKILL'):
        return {'term': term, 'suggested_entity_type': kind}
    assert corpus_review_decision(prop('Python'), index, {}, {})['decision'] == 'COVERED_EXISTING'
    assert corpus_review_decision(prop('Python', 'MAJOR'), index, {}, {})['decision'] == 'PENDING_ENTITY_REVIEW'
    assert corpus_review_decision(prop('Python/JavaScript'), index, {}, {})['concept_ids'] == ['js', 'py']
    assert corpus_review_decision(prop('Python/UnknownRareTool'), index, {}, {})['decision'] == 'PENDING_SEMANTIC_REVIEW'
    assert corpus_review_decision(prop('Python SDK'), index, {}, {})['decision'] == 'PENDING_SEMANTIC_REVIEW'


def corpus_semantic_fixture(tmp_path):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_mining import aggregate_proposals, output_schemas, review_rows
    from data_pipeline.taxonomy_release_validation import concept_id, validate_concepts
    data = tmp_path / 'data'
    mining, corpus = data / 'taxonomy_mining', data / 'corpus'
    mining.mkdir(parents=True)
    corpus.mkdir()
    body = 'Python, Mermaid.js, Jetpack Compose, UnknownRareTool'
    job = {'job_id': 'jd_test', 'source_id': 'tinix', 'source_row_index': 4, 'source_record_id': 7,
           'title_clean': 'Developer', 'description_clean': body, 'requirements_clean': None,
           'role_groups': ['BACKEND']}
    pq.write_table(pa.Table.from_pylist([job]), corpus / 'cleaned_jobs.parquet')
    corpus_hash = file_sha256(corpus / 'cleaned_jobs.parquet')
    (corpus / 'summary.json').write_text(json.dumps({'status': 'completed',
        'output_hashes': {'cleaned_jobs.parquet': corpus_hash}}), encoding='utf-8')
    evidence = []
    for term in ['Python', 'Mermaid', 'Jetpack Compose', 'UnknownRareTool']:
        start = body.index(term)
        evidence.append({'proposal_id': proposal_id('TECHNICAL_SKILL', normalize_term(term)),
                         'normalized_term': normalize_term(term), 'job_id': 'jd_test', 'source_id': 'tinix',
                         'source_row_index': 4, 'source_record_id': 7, 'field': 'description_clean',
                         'section': 'SKILLS', 'start': start, 'end': start + len(term), 'surface': term,
                         'context': body, 'suggested_entity_type': 'TECHNICAL_SKILL',
                         'rule_ids': ['test'], 'role_groups': ['BACKEND']})
    proposals = aggregate_proposals(evidence, {'jd_test': 'jd_test'})
    schemas = output_schemas()
    pq.write_table(pa.Table.from_pylist(proposals, schema=schemas[0]), mining / 'candidates.parquet')
    pq.write_table(pa.Table.from_pylist(evidence, schema=schemas[1]), mining / 'evidence.parquet')
    write_review(mining / 'review.csv', review_rows(proposals, evidence))
    manifest = {'status': 'completed', 'step': 'phase4d', 'proposal_count': len(proposals),
                'evidence_count': len(evidence), 'input_hashes': {'cleaned_jobs.parquet': corpus_hash},
                'output_hashes': {n: file_sha256(mining / n) for n in ('candidates.parquet', 'evidence.parquet', 'review.csv')}}
    (mining / 'summary.json').write_text(json.dumps(manifest), encoding='utf-8')
    concepts = validate_concepts([{'concept_id': concept_id('TECHNICAL_SKILL', name),
                                 'entity_type': 'TECHNICAL_SKILL', 'canonical': name, 'aliases': [], 'group': 'DEV_TOOL'}
                                for name in ['Python', 'Mermaid.js']])
    base = {'version': '1.0.0', 'status': 'VALIDATED', 'concept_count': 2, 'alias_count': 0,
            'source_hash': '0' * 64, 'runtime_hash': digest(concepts), 'concepts': concepts}
    base_path = tmp_path / 'base.json'
    base_path.write_text(json.dumps(base), encoding='utf-8')
    registry = tmp_path / 'registry.json'
    registry.write_text(json.dumps({'MOBILE': {'entity_types': ['TECHNICAL_SKILL'],
                                              'definition': 'Mobile application framework/toolkit.'},
                                      'DEV_TOOL': {'entity_types': ['TECHNICAL_SKILL'], 'definition': 'Development tool.'}}), encoding='utf-8')
    config = {'version': '1.1.0', 'base_runtime_hash': base['runtime_hash'],
              'mining_manifest_sha256': file_sha256(mining / 'summary.json'),
              'group_registry_path': str(registry), 'group_registry_sha256': file_sha256(registry),
              'concept_changes': [{'action': 'ADD', 'entity_type': 'TECHNICAL_SKILL',
                                  'canonical': 'Jetpack Compose', 'group': 'MOBILE', 'aliases': [],
                                  'definition': 'Android UI toolkit.', 'group_reason': 'Mobile UI development.',
                                  'sources': ['https://developer.android.com/compose'],
                                  'supporting_proposals': [['TECHNICAL_SKILL', 'Jetpack Compose']],
                                  'relations': [{'type': 'RELATED_TO', 'target_entity_type': 'TECHNICAL_SKILL',
                                                 'target': 'Python', 'reason': 'Synthetic structural test edge.'}]}]}
    config_path = tmp_path / 'decisions.json'
    config_path.write_text(json.dumps(config), encoding='utf-8')
    return data, base_path, config_path, tmp_path / 'out'


def test_corpus_semantic_review_repairs_cropped_spans_and_keeps_draft(tmp_path):
    from data_pipeline.taxonomy_review import build_corpus_taxonomy_review
    from data_pipeline.taxonomy_release_validation import validate_artifact
    args = corpus_semantic_fixture(tmp_path)
    base_hash = file_sha256(args[1])
    summary = build_corpus_taxonomy_review(*args, progress=lambda _: None)
    root = args[3] / 'taxonomy_review'
    artifact = json.loads((root / 'taxonomy_v1.1.0_draft.json').read_text())
    ledger = {r['term']: r for r in json.loads((root / 'candidate_review.json').read_text())}
    assert ledger['Mermaid']['decision'] == 'CONTEXTUAL_ALIGNMENT'
    assert ledger['Mermaid']['evidence_span_repairs'][0]['repaired_surface'] == 'Mermaid.js'
    assert ledger['UnknownRareTool']['decision'] == 'PENDING_SEMANTIC_REVIEW'
    assert ledger['UnknownRareTool']['admissible_evidence_count'] == 0
    assert summary['accounted_proposals'] == 4 and summary['pending_semantic_review'] == 1
    assert summary['added_directed_relations'] == 2
    assert file_sha256(args[1]) == base_hash
    assert 'Mermaid' not in next(c for c in artifact['concepts'] if c['canonical'] == 'Mermaid.js')['aliases']
    with pytest.raises(PipelineError, match='VALIDATED'):
        validate_artifact(artifact)


@pytest.mark.parametrize('rename', [False, True])
def test_corpus_terminal_exclusion_after_identity_redirect_has_no_admissible_evidence(tmp_path, rename):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_review import build_corpus_taxonomy_review, apply_reviewed_identity_replacements
    args = corpus_semantic_fixture(tmp_path)
    build_corpus_taxonomy_review(*args, progress=lambda _: None)
    output = args[3] / 'taxonomy_review'
    artifact = json.loads((output / 'taxonomy_v1.1.0_draft.json').read_text())
    rows = artifact['concepts']
    cfg = json.loads(args[2].read_text())
    selected = next(c for c in rows if c['canonical'] == 'Jetpack Compose')
    if rename:
        cfg['concept_identity_replacements'] = [dict(source=selected['canonical'],
            source_concept_id=selected['concept_id'], target='Jetpack Compose UI Toolkit',
            definition='Synthetic identity correction.', reason='Synthetic verified full name.',
            sources=['synthetic-test'])]
        redirects = apply_reviewed_identity_replacements(rows, cfg['concept_identity_replacements'])
        selected = next(c for c in rows if c['concept_id'] == redirects[selected['concept_id']])
    cfg['concept_exclusions'] = [dict(concept_id=selected['concept_id'], canonical=selected['canonical'],
        concept_hash=digest(selected), reason='Synthetic terminal semantic rejection.', sources=['synthetic-test'])]
    args[2].write_text(json.dumps(cfg), encoding='utf-8')
    args = (*args[:3], tmp_path / 'excluded-output')
    output = args[3] / 'taxonomy_review'
    summary = build_corpus_taxonomy_review(*args, progress=lambda _: None)
    final = json.loads((output / 'taxonomy_v1.1.0_draft.json').read_text())
    ledger = {r['term']: r for r in json.loads((output / 'candidate_review.json').read_text())}
    assert ledger['Jetpack Compose']['decision'] == 'EXCLUDE_FINAL_SEMANTIC'
    assert ledger['Jetpack Compose']['concept_ids'] == []
    assert ledger['Jetpack Compose']['admissible_evidence_count'] == 0
    assert selected['concept_id'] not in {c['concept_id'] for c in final['concepts']}
    assert all(not c.get('relations') for c in final['concepts'])
    assert summary['added_directed_relations'] == 0


def test_corpus_semantic_review_rejects_tampered_evidence_even_with_updated_hash(tmp_path):
    from data_pipeline.taxonomy_review import build_corpus_taxonomy_review
    args = corpus_semantic_fixture(tmp_path)
    mining = args[0] / 'taxonomy_mining'
    table = pq.read_table(mining / 'evidence.parquet')
    rows = table.to_pylist()
    rows[0]['start'] += 1
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), mining / 'evidence.parquet')
    manifest = json.loads((mining / 'summary.json').read_text())
    manifest['output_hashes']['evidence.parquet'] = file_sha256(mining / 'evidence.parquet')
    (mining / 'summary.json').write_text(json.dumps(manifest))
    config = json.loads(args[2].read_text())
    config['mining_manifest_sha256'] = file_sha256(mining / 'summary.json')
    args[2].write_text(json.dumps(config))
    with pytest.raises(PipelineError, match='Evidence span'):
        build_corpus_taxonomy_review(*args, progress=lambda _: None)


def test_corpus_semantic_review_rejects_unobserved_alias(tmp_path):
    from data_pipeline.taxonomy_review import build_corpus_taxonomy_review
    args = corpus_semantic_fixture(tmp_path)
    config = json.loads(args[2].read_text())
    config['concept_changes'][0]['aliases'] = ['Unseen Alias']
    args[2].write_text(json.dumps(config))
    with pytest.raises(PipelineError, match='directly reviewed proposal'):
        build_corpus_taxonomy_review(*args, progress=lambda _: None)


def test_known_identity_does_not_approve_cropped_occurrence(tmp_path):
    from data_pipeline.taxonomy_review import build_corpus_taxonomy_review
    args = corpus_semantic_fixture(tmp_path)
    base = json.loads(args[1].read_text())
    from data_pipeline.taxonomy_release_validation import concept_id
    from data_pipeline.hashing import digest
    base['concepts'].append({'concept_id': concept_id('TECHNICAL_SKILL', 'Mermaid'),
        'entity_type': 'TECHNICAL_SKILL', 'canonical': 'Mermaid', 'aliases': [], 'group': 'DEV_TOOL'})
    from data_pipeline.taxonomy_release_validation import validate_concepts
    base['concepts'] = validate_concepts(base['concepts'])
    base['concept_count'] = 3
    base['runtime_hash'] = digest(base['concepts'])
    args[1].write_text(json.dumps(base))
    config = json.loads(args[2].read_text())
    config['base_runtime_hash'] = base['runtime_hash']
    args[2].write_text(json.dumps(config))
    build_corpus_taxonomy_review(*args, progress=lambda _: None)
    ledger = json.loads((args[3] / 'taxonomy_review/candidate_review.json').read_text())
    row = next(x for x in ledger if x['term'] == 'Mermaid')
    assert row['decision'] == 'CONTEXTUAL_ALIGNMENT'
    assert row['evidence_span_repairs'][0]['repaired_surface'] == 'Mermaid.js'
    assert row['excluded_evidence'][0]['decision'] == 'EXCLUDE_PARTIAL_TOKEN'


def test_alias_transfer_preserves_identity_and_changes_only_owner(tmp_path):
    from data_pipeline.taxonomy_review import build_corpus_taxonomy_review
    from data_pipeline.taxonomy_release_validation import validate_concepts
    from data_pipeline.hashing import digest
    args = corpus_semantic_fixture(tmp_path)
    base = json.loads(args[1].read_text())
    next(x for x in base['concepts'] if x['canonical'] == 'Python')['aliases'] = ['UnknownRareTool']
    base['concepts'] = validate_concepts(base['concepts'])
    base['alias_count'] = 1
    base['runtime_hash'] = digest(base['concepts'])
    args[1].write_text(json.dumps(base))
    original = file_sha256(args[1])
    c = json.loads(args[2].read_text())
    c['base_runtime_hash'] = base['runtime_hash']
    c['alias_transfers'] = [{'entity_type': 'TECHNICAL_SKILL', 'alias': 'UnknownRareTool',
        'source': 'Python', 'target': 'Mermaid.js', 'reason': 'Synthetic ownership correction fixture.',
        'sources': ['synthetic-test'], 'supporting_proposals': [['TECHNICAL_SKILL','UnknownRareTool']]}]
    args[2].write_text(json.dumps(c))
    summary = build_corpus_taxonomy_review(*args, progress=lambda _: None)
    artifact = json.loads((args[3] / 'taxonomy_review/taxonomy_v1.1.0_draft.json').read_text())
    assert 'UnknownRareTool' in next(x for x in artifact['concepts'] if x['canonical'] == 'Mermaid.js')['aliases']
    assert 'UnknownRareTool' not in next(x for x in artifact['concepts'] if x['canonical'] == 'Python')['aliases']
    assert summary['alias_owner_corrections'] == 1
    assert file_sha256(args[1]) == original


def test_known_label_quarantines_unrepairable_partial_evidence(tmp_path):
    from data_pipeline.taxonomy_review import build_corpus_taxonomy_review
    from data_pipeline.taxonomy_release_validation import concept_id, validate_concepts
    from data_pipeline.hashing import digest
    args = corpus_semantic_fixture(tmp_path)
    base = json.loads(args[1].read_text())
    x = next(x for x in base['concepts'] if x['canonical'] == 'Mermaid.js')
    x['canonical'] = 'Mermaid'
    x['concept_id'] = concept_id('TECHNICAL_SKILL', 'Mermaid')
    base['concepts'] = validate_concepts(base['concepts'])
    base['runtime_hash'] = digest(base['concepts'])
    args[1].write_text(json.dumps(base))
    c = json.loads(args[2].read_text())
    c['base_runtime_hash'] = base['runtime_hash']
    args[2].write_text(json.dumps(c))
    build_corpus_taxonomy_review(*args, progress=lambda _: None)
    row = next(x for x in json.loads((args[3] / 'taxonomy_review/candidate_review.json').read_text()) if x['term']=='Mermaid')
    assert row['decision'] == 'COVERED_EXISTING'
    assert len(row['excluded_evidence']) == 1
    assert not row['evidence_span_repairs']
    assert row['admissible_evidence_count'] == 0


def test_explicit_rejection_is_not_overwritten_by_span_repair_or_guard(tmp_path):
    from data_pipeline.taxonomy_review import build_corpus_taxonomy_review
    args = corpus_semantic_fixture(tmp_path)
    config = json.loads(args[2].read_text())
    config['proposal_decisions'] = [{'proposed_entity_type': 'TECHNICAL_SKILL', 'term': 'Mermaid',
        'decision': 'REJECT_FRAGMENT', 'reason': 'Explicit decision excludes the mined fragment itself, not the complete Mermaid.js concept.'}]
    args[2].write_text(json.dumps(config))
    build_corpus_taxonomy_review(*args, progress=lambda _: None)
    row = next(x for x in json.loads((args[3] / 'taxonomy_review/candidate_review.json').read_text()) if x['term']=='Mermaid')
    assert row['decision'] == 'REJECT_FRAGMENT'
    assert row['admissible_evidence_count'] == 0
    assert not row['evidence_span_repairs']
    assert not row['concept_ids']


def test_verified_checkpoint_replays_uniform_decision_and_rejects_projection_tamper(tmp_path):
    from data_pipeline.taxonomy_review import verified_semantic_checkpoint
    args = corpus_semantic_fixture(tmp_path)
    evidence = pq.read_table(args[0] / 'taxonomy_mining/evidence.parquet').to_pylist()
    item = evidence[0]
    record = {'proposal_id': item['proposal_id'], 'status': 'RESOLVED',
        'action': 'REJECT_FRAGMENT', 'semantic_reason': 'Synthetic fragment decision.',
        'human_approved': False, 'target_concept_ids': [], 'evidence': [item]}
    folder = tmp_path / 'checkpoint'
    (folder / 'batches').mkdir(parents=True)
    batch = folder / 'batches/batch_0001.json'
    batch.write_text(json.dumps({'batch_id': batch.stem, 'decisions': [record]}))
    ledger = folder / 'progress_ledger.csv'
    ledger.write_text('synthetic-ledger')
    payload = {'input_pins': {}, 'batch_hashes': {batch.name: file_sha256(batch)},
        'progress_ledger_sha256': file_sha256(ledger), 'proposal_review': {
            'ordered_proposal_ids': [item['proposal_id']], 'initial_completed_decisions': [],
            'completed_in_this_checkpoint': [record]}}
    path = folder / 'checkpoint.json'
    path.write_text(json.dumps(payload))
    records = verified_semantic_checkpoint(path, file_sha256(path), {item['proposal_id']: [item]})
    occurrences = records[item['proposal_id']]['occurrence_decisions']
    assert len(occurrences) == 1 and not occurrences[0]['target_concept_ids']
    assert occurrences[0]['review_scope'] == 'UNIFORM_EXPLICIT_PROPOSAL_DECISION'
    # Rehashing a forged projection cannot make it agree with immutable batches.
    payload['proposal_review']['completed_in_this_checkpoint'][0]['action'] = 'APPROVED_ALIAS'
    path.write_text(json.dumps(payload))
    with pytest.raises(PipelineError, match='projection'):
        verified_semantic_checkpoint(path, file_sha256(path), {item['proposal_id']: [item]})


def test_verified_checkpoint_rejects_missing_corpus_occurrence(tmp_path):
    from data_pipeline.taxonomy_review import verified_semantic_checkpoint
    args = corpus_semantic_fixture(tmp_path)
    item = pq.read_table(args[0] / 'taxonomy_mining/evidence.parquet').to_pylist()[0]
    record = {'proposal_id': item['proposal_id'], 'status': 'RESOLVED',
        'action': 'REJECT_FRAGMENT', 'semantic_reason': 'Synthetic decision.',
        'human_approved': False, 'target_concept_ids': [], 'evidence': [item]}
    folder = tmp_path / 'checkpoint'
    (folder / 'batches').mkdir(parents=True)
    ledger = folder / 'progress_ledger.csv'
    ledger.write_text('synthetic-ledger')
    payload = {'input_pins': {}, 'batch_hashes': {},
        'progress_ledger_sha256': file_sha256(ledger), 'proposal_review': {
            'ordered_proposal_ids': [item['proposal_id']], 'initial_completed_decisions': [record],
            'completed_in_this_checkpoint': [record]}}
    path = folder / 'checkpoint.json'
    path.write_text(json.dumps(payload))
    with pytest.raises(PipelineError, match='evidence differs'):
        verified_semantic_checkpoint(path, file_sha256(path), {item['proposal_id']: [item, item]})


def test_reviewed_merge_redirects_edges_and_preserves_distinct_entity_types():
    from data_pipeline.taxonomy_review import apply_reviewed_concept_merges
    rows = [
        {'concept_id': 'old', 'entity_type': 'TECHNICAL_SKILL', 'canonical': 'UI/UX',
         'aliases': [], 'relations': [{'type': 'RELATED_TO', 'target_concept_id': 'consumer'}]},
        {'concept_id': 'retained', 'entity_type': 'TECHNICAL_SKILL', 'canonical': 'UI/UX Design',
         'aliases': ['UX/UI'], 'relations': [{'type': 'RELATED_TO', 'target_concept_id': 'old'}]},
        {'concept_id': 'consumer', 'entity_type': 'ROLE', 'canonical': 'UI/UX Designer',
         'aliases': [], 'relations': [{'type': 'RELATED_TO', 'target_concept_id': 'old'},
                                    {'type': 'RELATED_TO', 'target_concept_id': 'retained'}]}]
    merge = {'source_concept_id': 'old', 'target_concept_id': 'retained',
        'source': 'UI/UX', 'target': 'UI/UX Design', 'reason': 'Synthetic synonym merge.',
        'sources': ['synthetic-test']}
    assert apply_reviewed_concept_merges(rows, [merge]) == {'old': 'retained'}
    assert len(rows) == 2
    assert 'UI/UX' in rows[0]['aliases']
    assert rows[0]['relations'] == [{'type': 'RELATED_TO', 'target_concept_id': 'consumer'}]
    assert rows[1]['relations'] == [{'type': 'RELATED_TO', 'target_concept_id': 'retained'}]
    merge.update(source_concept_id='consumer', source='UI/UX Designer')
    with pytest.raises(PipelineError, match='cross-type'):
        apply_reviewed_concept_merges(rows, [merge])


def test_reviewed_relation_correction_preserves_other_edges_and_symmetry():
    from data_pipeline.taxonomy_review import apply_reviewed_concept_updates
    rows = [
        {'concept_id': 'writing', 'canonical': 'Scientific Writing', 'entity_type': 'TECHNICAL_SKILL',
         'aliases': [], 'group': 'DIGITAL_MARKETING', 'relations': [
             {'type': 'RELATED_TO', 'target_concept_id': 'marketing'},
             {'type': 'SPECIALIZATION_OF', 'target_concept_id': 'content'}]},
        {'concept_id': 'marketing', 'canonical': 'Digital Marketing', 'entity_type': 'TECHNICAL_SKILL',
         'aliases': [], 'relations': [{'type': 'RELATED_TO', 'target_concept_id': 'writing'}]},
        {'concept_id': 'content', 'canonical': 'Content Writing', 'entity_type': 'TECHNICAL_SKILL',
         'aliases': [], 'relations': []},
    ]
    change = {'concept_id': 'writing', 'canonical': 'Scientific Writing',
        'reason': 'Synthetic explicit correction.', 'sources': ['synthetic-test'],
        'group': 'CONTENT_WRITING', 'group_reason': 'Writing practice.',
        'remove_relations': [{'type': 'RELATED_TO', 'target_concept_id': 'marketing',
                             'reason': 'No direct semantic basis.', 'sources': ['synthetic-test']}],
        'add_relations': [{'type': 'RELATED_TO', 'target_concept_id': 'content',
                          'reason': 'Writing competency.', 'sources': ['synthetic-test']}]}
    apply_reviewed_concept_updates(rows, [change], {'CONTENT_WRITING': {
        'entity_types': ['TECHNICAL_SKILL'], 'definition': 'Writing.'}})
    assert rows[0]['group'] == 'CONTENT_WRITING'
    assert rows[1]['relations'] == []
    assert rows[2]['relations'] == [{'type': 'RELATED_TO', 'target_concept_id': 'writing'}]
    assert {'type': 'SPECIALIZATION_OF', 'target_concept_id': 'content'} in rows[0]['relations']
    change['remove_relations'] = []
    change['add_relations'][0]['target_concept_id'] = 'missing'
    with pytest.raises(PipelineError, match='relation correction'):
        apply_reviewed_concept_updates(rows, [change], {'CONTENT_WRITING': {
            'entity_types': ['TECHNICAL_SKILL'], 'definition': 'Writing.'}})


def test_whole_semantic_audit_rejects_missing_alias_edge_and_stale_snapshot():
    import copy
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_review import verify_whole_concept_semantic_audit
    concept = {'concept_id': 'synthetic', 'canonical': 'Python', 'entity_type': 'TECHNICAL_SKILL',
               'group': 'PROGRAMMING_LANGUAGE', 'aliases': ['Python language'], 'relations': []}
    record = {'concept_id': 'synthetic', 'status': 'APPROVED', 'review_actor': 'CODEX_AGENT',
        'human_approved': False, 'concept_hash': digest(concept), 'definition': 'Synthetic definition.',
        'identity_reason': 'Synthetic identity review.', 'entity_reason': 'Programming competency.',
        'group_reason': 'Language.', 'sources': ['synthetic-test'], 'completed_at': 'synthetic-time',
        'alias_decisions': [{'alias': 'Python language', 'reason': 'Qualified language identity.',
                             'sources': ['synthetic-test']}],
        'relation_decisions': [], 'no_relation_reason': 'Independent identity in this fixture.'}
    assert verify_whole_concept_semantic_audit([concept], [record])['synthetic'] == record
    with pytest.raises(PipelineError, match='every concept'):
        verify_whole_concept_semantic_audit([concept], [])
    incomplete = copy.deepcopy(record)
    incomplete['alias_decisions'] = []
    with pytest.raises(PipelineError, match='retained alias'):
        verify_whole_concept_semantic_audit([concept], [incomplete])
    changed = copy.deepcopy(concept)
    changed['group'] = 'BACKEND'
    with pytest.raises(PipelineError, match='stale'):
        verify_whole_concept_semantic_audit([changed], [record])
    changed = copy.deepcopy(concept)
    changed['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': 'other'}]
    incomplete = copy.deepcopy(record)
    incomplete['concept_hash'] = digest(changed)
    with pytest.raises(PipelineError, match='retained relation'):
        verify_whole_concept_semantic_audit([changed], [incomplete])


def test_identity_replacement_redirects_incoming_edges_without_generic_alias():
    from data_pipeline.taxonomy_release_validation import concept_id
    from data_pipeline.taxonomy_review import apply_reviewed_identity_replacements
    old = concept_id('TECHNICAL_SKILL', 'Quadient Scalar')
    new = concept_id('TECHNICAL_SKILL', 'Quadient Inspire Scaler')
    rows = [{'concept_id': old, 'entity_type': 'TECHNICAL_SKILL', 'canonical': 'Quadient Scalar',
             'aliases': [], 'group': 'ENTERPRISE_BUSINESS_TOOL', 'relations': []},
            {'concept_id': 'consumer', 'entity_type': 'TECHNICAL_SKILL', 'canonical': 'Quadient Inspire',
             'aliases': [], 'relations': [{'type': 'RELATED_TO', 'target_concept_id': old}]}]
    change = {'source_concept_id': old, 'source': 'Quadient Scalar', 'target': 'Quadient Inspire Scaler',
              'definition': 'Synthetic verified product definition.', 'reason': 'Synthetic spelling correction.',
              'sources': ['synthetic-test']}
    assert apply_reviewed_identity_replacements(rows, [change]) == {old: new}
    corrected = next(c for c in rows if c['concept_id'] == new)
    assert corrected['aliases'] == ['Quadient Scalar']
    assert rows[0]['relations'][0]['target_concept_id'] == new
    assert len(rows) == 2 and 'Scalar' not in corrected['aliases']


@pytest.mark.parametrize('discarded', [['Apache Luigi'], ['missing'], ['Luigi']])
def test_identity_replacement_rejects_false_prefix_without_losing_edges(discarded):
    from data_pipeline.taxonomy_release_validation import concept_id
    from data_pipeline.taxonomy_review import apply_reviewed_identity_replacements
    old = concept_id('TECHNICAL_SKILL', 'Apache Luigi')
    new = concept_id('TECHNICAL_SKILL', 'Luigi')
    rows = [dict(concept_id=old, entity_type='TECHNICAL_SKILL', canonical='Apache Luigi', aliases=['Luigi'], relations=[]),
            dict(concept_id='consumer', entity_type='TECHNICAL_SKILL', canonical='Pipeline', aliases=[], relations=[dict(type='RELATED_TO', target_concept_id=old)])]
    change = dict(source_concept_id=old, source='Apache Luigi', target='Luigi', definition='Synthetic workflow tool.', reason='Synthetic attribution correction.', sources=['synthetic-test'], discard_aliases=discarded)
    if discarded != ['Apache Luigi']:
        with pytest.raises(PipelineError, match='alias rejection'):
            apply_reviewed_identity_replacements(rows, [change])
        assert len(rows) == 2 and rows[0]['concept_id'] == old
        return
    assert apply_reviewed_identity_replacements(rows, [change]) == {old: new}
    target = next(c for c in rows if c['concept_id'] == new)
    assert target['canonical'] == 'Luigi' and target['aliases'] == []
    assert rows[0]['relations'] == [dict(type='RELATED_TO', target_concept_id=new)]


def test_reviewed_alias_transfer_preserves_identity_and_rejects_other_owner():
    import copy
    from data_pipeline.taxonomy_review import apply_reviewed_concept_updates
    rows = [
        {'concept_id': 'artifact', 'entity_type': 'TECHNICAL_SKILL',
         'canonical': 'User Interface', 'aliases': ['User interface designing']},
        {'concept_id': 'skill', 'entity_type': 'TECHNICAL_SKILL',
         'canonical': 'UI Design', 'aliases': []}]
    changes = [
        {'concept_id': 'skill', 'canonical': 'UI Design',
         'add_aliases': ['User interface designing', 'user interface designing'],
         'reason': 'Synthetic scope correction.', 'sources': ['synthetic-test']},
        {'concept_id': 'artifact', 'canonical': 'User Interface',
         'remove_aliases': ['User interface designing'],
         'reason': 'Synthetic scope correction.', 'sources': ['synthetic-test']}]
    original = copy.deepcopy(rows)
    apply_reviewed_concept_updates(rows, changes, {})
    assert rows[0]['aliases'] == []
    assert rows[1]['aliases'] == ['User interface designing']
    assert rows[0]['concept_id'] == 'artifact' and rows[1]['concept_id'] == 'skill'
    with pytest.raises(PipelineError, match='another concept'):
        apply_reviewed_concept_updates(original, changes[:1], {})


def test_relation_audit_redirects_identity_and_does_not_claim_removed_edge():
    from data_pipeline.taxonomy_review import project_reviewed_relation_audit
    concepts = [
        {'concept_id': 'retained', 'relations': [
            {'type': 'RELATED_TO', 'target_concept_id': 'consumer'}]},
        {'concept_id': 'consumer', 'relations': []}]
    audit = [
        {'source_concept_id': 'old', 'target_concept_id': 'consumer', 'type': 'RELATED_TO'},
        {'source_concept_id': 'old', 'target_concept_id': 'retained', 'type': 'RELATED_TO'}]
    projected = project_reviewed_relation_audit(audit, concepts, {'old': 'retained'})
    assert projected[0]['original_source_concept_id'] == 'old'
    assert projected[0]['source_concept_id'] == 'retained'
    assert projected[0]['retained_in_final_snapshot'] is True
    assert projected[1]['retained_in_final_snapshot'] is False
    with pytest.raises(PipelineError, match='missing final concept'):
        project_reviewed_relation_audit([
            {'source_concept_id': 'missing', 'target_concept_id': 'consumer', 'type': 'RELATED_TO'}],
            concepts, {})


def test_concept_audit_batches_preserve_terminal_proof_and_expose_unreviewed(tmp_path):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_review import commit_concept_semantic_audit_batch
    from data_pipeline.reporting import atomic_json
    rows = [{'concept_id': name, 'canonical': name, 'aliases': [], 'relations': []}
            for name in ('reviewed', 'unreviewed')]
    atomic_json(tmp_path / 'checkpoint.json', {})
    record = {'concept_id': 'reviewed', 'status': 'SEMANTIC_BLOCKED',
              'concept_hash': digest(rows[0]), 'human_approved': False,
              'blocking_questions': ['Synthetic ambiguous meaning.'],
              'sources_needed': ['Synthetic authoritative definition.']}
    state = commit_concept_semantic_audit_batch(tmp_path, 'concept_batch_0001_fixture', rows, [record])
    assert state['approved_concept_ids'] == []
    assert state['blocked_concept_ids'] == ['reviewed']
    assert state['unaudited_concept_ids'] == ['unreviewed']
    with pytest.raises(PipelineError, match='immutable'):
        commit_concept_semantic_audit_batch(tmp_path, 'concept_batch_0001_fixture', rows, [record])
    with pytest.raises(PipelineError, match='prior review hash'):
        commit_concept_semantic_audit_batch(tmp_path, 'concept_batch_0002_fixture', rows, [record])
    record['supersedes_audit_hash'] = digest(record)
    state = commit_concept_semantic_audit_batch(tmp_path, 'concept_batch_0002_fixture', rows, [record])
    assert len(state['batch_hashes']) == 2
    path = tmp_path / 'concept_semantic_batches/concept_batch_0001_fixture.json'
    path.write_text('{}', encoding='utf-8')
    with pytest.raises(PipelineError, match='hash mismatch'):
        commit_concept_semantic_audit_batch(tmp_path, 'concept_batch_0003_fixture', rows, [record])


def test_semantic_packets_share_symmetric_edges_without_approving_concepts():
    from data_pipeline.taxonomy_review import prepare_concept_semantic_review_packets
    rows = [dict(concept_id=x, canonical=x, entity_type='TECHNICAL_SKILL',
                 group='TEST', aliases=[], relations=[dict(type='RELATED_TO', target_concept_id=y)])
            for x,y in [('a','b'), ('b','a')]]
    packets = prepare_concept_semantic_review_packets(rows, new_ids=['b'])
    assert packets['status'] == 'PREPARED_NOT_REVIEWED'
    assert packets['concept_count'] == 2 and packets['unique_relation_count'] == 1
    assert packets['packets'][0]['concepts'][0]['concept_id'] == 'b'
    assert all('status' not in c for p in packets['packets'] for c in p['concepts'])
    assert len({r for c in packets['packets'][0]['concepts'] for r in c['relation_refs']}) == 1
    with pytest.raises(PipelineError, match='Unknown'):
        prepare_concept_semantic_review_packets(rows, approved_ids=['missing'])
    rows[0]['relations'][0]['target_concept_id'] = 'missing'
    with pytest.raises(PipelineError, match='Dangling'):
        prepare_concept_semantic_review_packets(rows)


def test_semantic_matrix_flags_owner_conflicts_without_granting_approval():
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_review import prepare_semantic_review_matrix
    rows = [dict(concept_id=x, canonical=x, entity_type='TECHNICAL_SKILL',
                 group='TEST', aliases=['shared'], relations=[])
            for x in ('a', 'b')]
    registry = {'TEST': dict(definition='Synthetic group', entity_types=['ROLE'])}
    matrix = prepare_semantic_review_matrix(rows, registry, approved_ids=['a'])
    assert matrix['snapshot_hash'] == digest(rows)
    assert len(matrix['aliases']) == 2
    assert {c['status'] for c in matrix['concepts']} == {'PRIOR_APPROVED', 'UNREVIEWED'}
    assert all(c['decision'] is None and not c['evidence_refs'] for c in matrix['concepts'])
    assert all('OWNER_COLLISION' in c['warnings'] and 'GROUP_TYPE_MISMATCH' in c['warnings']
               for c in matrix['concepts'])
    rows[0]['aliases'] = []
    assert prepare_semantic_review_matrix(rows, registry)['snapshot_hash'] != matrix['snapshot_hash']
    with pytest.raises(PipelineError, match='Unknown'):
        prepare_semantic_review_matrix(rows, registry, approved_ids=['missing'])


def test_terminal_exclusion_removes_incident_edges_and_rejects_stale_decision():
    import copy
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_review import apply_reviewed_concept_exclusions
    rows = [dict(concept_id=x, canonical=x, aliases=[], relations=[
        dict(type='RELATED_TO', target_concept_id=y)]) for x, y in [('a', 'b'), ('b', 'a')]]
    original = copy.deepcopy(rows)
    decision = dict(concept_id='a', canonical='a', concept_hash=digest(rows[0]),
                    reason='Synthetic identity cannot be established.', sources=['synthetic'])
    audit = apply_reviewed_concept_exclusions(rows, [decision])
    assert rows == [dict(concept_id='b', canonical='b', aliases=[], relations=[])]
    assert audit[0]['excluded_concept'] == original[0]
    original[0]['aliases'].append('changed')
    with pytest.raises(PipelineError, match='stale'):
        apply_reviewed_concept_exclusions(original, [decision])
    assert len(original) == 2

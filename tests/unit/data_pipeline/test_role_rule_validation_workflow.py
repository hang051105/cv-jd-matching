import csv
import json
from pathlib import Path

import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.hashing import file_sha256
from data_pipeline import role_rule_validation as workflow

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def corpus(tmp_path):
    data = tmp_path / 'data'
    folder = data / 'role_filter'
    folder.mkdir(parents=True)
    (data / 'config').mkdir()
    (data / 'config/role_title_rules_v2.json').write_bytes((ROOT / 'data/config/role_title_rules_v2.json').read_bytes())
    candidates = []
    for title, status, count in [('backend developer', 'STRONG', 5), ('ba kiêm tester', 'AMBIGUOUS', 1), ('java developer', 'POSSIBLE', 1)]:
        candidates.append({'title_normalized': title, 'total_count': count,
                           'source_counts': {'vietjobs': 0, 'it_job_posting': 0, 'tinix': count},
                           'raw_title_examples': [title], 'candidate_status': status,
                           'candidate_groups': ['BACKEND'], 'candidate_signals': [{'rule_id': 'old_seed'}]})
    inventory = [{k: v for k, v in item.items() if not k.startswith('candidate_')} for item in candidates]
    for name, rows in [('title_inventory.jsonl', inventory), ('candidate_titles.jsonl', candidates)]:
        (folder / name).write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8')
    manifest = {'status': 'completed', 'step': 'phase4b.1', 'unique_normalized_titles': 3, 'rows_with_title': 7,
                'candidate_status_counts': {s: {'titles': 1 if s != 'NONE' else 0} for s in ('STRONG', 'POSSIBLE', 'AMBIGUOUS', 'NONE')},
                'output_hashes': {name: file_sha256(folder / name) for name in ('title_inventory.jsonl', 'candidate_titles.jsonl')}}
    (folder / 'summary.json').write_text(json.dumps(manifest), encoding='utf-8')
    # This is deliberately unreadable as Parquet: validation must never open it.
    (folder / 'title_records.parquet').write_bytes(b'not parquet')
    return data


def test_success_lifecycle_blank_labels_frozen_inputs_and_determinism(corpus, monkeypatch):
    folder = corpus / 'role_filter'
    originals = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    states, messages = [], []
    original_atomic = workflow.atomic_json

    def record(path, value):
        if path.name == 'summary.json':
            states.append(value['status'])
            if value['status'] == 'completed':
                assert (path.parent / 'REPORT.md').exists()
                assert (path.parent / 'title_rule_validation.csv').exists()
        return original_atomic(path, value)

    monkeypatch.setattr(workflow, 'atomic_json', record)
    result = workflow.run_role_rule_validation(corpus, progress=messages.append)
    assert states == ['running', 'completed']
    assert result['step'] == 'phase4b.2'
    assert result['selection_statistics']['high_frequency_titles'] == 1
    assert result['selection_statistics']['ambiguous_titles'] == 1
    assert messages[0].startswith('[4B.2] loading')
    assert messages[-1] == '[4B.2] completed'
    destination = folder / 'validation'
    with (destination / 'title_rule_validation.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert rows
    assert all(row[field] == '' for row in rows for field in workflow.HUMAN_FIELDS)
    outputs = {name: (destination / name).read_bytes() for name in result['output_hashes']}
    second = workflow.run_role_rule_validation(corpus)
    assert result['output_hashes'] == second['output_hashes']
    assert all((destination / name).read_bytes() == value for name, value in outputs.items())
    assert all((folder / name).read_bytes() == value for name, value in originals.items())
    assert not (corpus / '.phase4b2.lock').exists()
    assert not (corpus / 'raw').exists()
    assert not (corpus / 'inspection').exists()


@pytest.mark.parametrize('exception,status', [(RuntimeError('failure'), 'failed'), (KeyboardInterrupt(), 'interrupted')])
def test_failure_and_interrupt_release_lock(corpus, monkeypatch, exception, status):
    def stop(*args):
        raise exception
    monkeypatch.setattr(workflow, 'propose_title', stop)
    with pytest.raises(type(exception)):
        workflow.run_role_rule_validation(corpus)
    summary = json.loads((corpus / 'role_filter/validation/summary.json').read_text(encoding='utf-8'))
    assert summary['status'] == status
    assert not (corpus / '.phase4b2.lock').exists()


def test_corrupt_frozen_input_fails_without_repair(corpus):
    path = corpus / 'role_filter/title_inventory.jsonl'
    path.write_text('{}\n', encoding='utf-8')
    with pytest.raises(PipelineError, match='hash mismatch'):
        workflow.run_role_rule_validation(corpus)
    assert path.read_text(encoding='utf-8') == '{}\n'
    assert not (corpus / '.phase4b2.lock').exists()


def test_existing_foreign_lock_is_preserved(corpus):
    lock = corpus / '.phase4b2.lock'
    lock.write_text('other process', encoding='utf-8')
    with pytest.raises(PipelineError, match='lock exists'):
        workflow.run_role_rule_validation(corpus)
    assert lock.read_text(encoding='utf-8') == 'other process'


def test_human_notes_prevent_overwrite_and_preserve_summary(corpus):
    workflow.run_role_rule_validation(corpus)
    path = corpus / 'role_filter/validation/title_rule_validation.csv'
    summary = path.parent / 'summary.json'
    previous_summary = summary.read_bytes()
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        fields, rows = reader.fieldnames, list(reader)
    rows[0]['human_notes'] = 'My review is in progress'
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    labelled = path.read_bytes()
    with pytest.raises(PipelineError, match='refusing to overwrite'):
        workflow.run_role_rule_validation(corpus)
    assert path.read_bytes() == labelled
    assert summary.read_bytes() == previous_summary
    assert not (corpus / '.phase4b2.lock').exists()


def test_publication_failure_never_leaves_completed_summary(corpus, monkeypatch):
    workflow.run_role_rule_validation(corpus)
    original = workflow.os.replace
    def fail_report(src, dst):
        if Path(dst).name == 'REPORT.md':
            raise OSError('publication failed')
        return original(src, dst)
    monkeypatch.setattr(workflow.os, 'replace', fail_report)
    with pytest.raises(OSError):
        workflow.run_role_rule_validation(corpus)
    summary = json.loads((corpus / 'role_filter/validation/summary.json').read_text(encoding='utf-8'))
    assert summary['status'] == 'failed'
    assert not (corpus / '.phase4b2.lock').exists()


def test_cli_dispatch_is_separate_and_flushes(corpus, monkeypatch):
    from data_pipeline import __main__ as cli
    calls = []
    monkeypatch.setattr(workflow, 'run_role_rule_validation', lambda data, **kw: calls.append((data, kw)))
    cli.main(['role-rule-validation', '--data-dir', str(corpus)])
    assert calls[0][0] == corpus
    assert callable(calls[0][1]['progress'])

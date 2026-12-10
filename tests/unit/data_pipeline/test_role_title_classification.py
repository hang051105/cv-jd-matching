import ast
import csv
import json
from pathlib import Path

import pytest
import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.errors import PipelineError
from data_pipeline.hashing import file_sha256
from data_pipeline.role_rule_proposals import load_proposed_rules
from data_pipeline.role_title_decisions import classification_rules, decide_title, load_human_labels, STATUSES
from data_pipeline.role_title_classification import run_title_classification, TITLE_COLUMNS
from data_pipeline.role_titles import normalize_title
from data_pipeline.role_title_readers import record_schema

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def rules():
    return classification_rules(load_proposed_rules(ROOT / 'data/config/role_title_rules_v2.json')[1])


@pytest.mark.parametrize('title,status,group', [
    ('Backend Developer', 'KEEP', 'BACKEND'), ('Frontend Developer', 'KEEP', 'FRONTEND'),
    ('Fullstack Developer', 'KEEP', 'FULLSTACK'), ('Business Analyst', 'KEEP', 'BUSINESS_ANALYST'),
    ('Data Analyst', 'KEEP', 'DATA_ANALYST'), ('Software Tester', 'KEEP', 'QA_QC_TEST'),
    ('Manual Tester', 'KEEP', 'QA_QC_TEST'), ('Automation Tester', 'KEEP', 'QA_QC_TEST'),
    ('Kiểm thử phần mềm', 'KEEP', 'QA_QC_TEST'),
    *[(t, 'NEED_DESCRIPTION', None) for t in ['Java Developer', '.NET Developer', 'Python Developer', 'PHP Developer',
      'Node.js Developer', 'Web Developer', 'Software Developer', 'Software Engineer', 'System Analyst',
      'QA', 'QC', 'QA Engineer', 'QC Engineer', 'QA Manager', 'QC Manager', 'Test Engineer', 'QA/QC']],
    *[(t, 'OUTSIDE', None) for t in ['QC thực phẩm', 'QC cơ khí', 'QA may mặc', 'QA pharma', 'manufacturing QA/QC',
      'Data Scientist', 'Data Engineer', 'Machine Learning Engineer', 'AI Engineer', 'DevOps Engineer',
      'Cloud Engineer', 'Mobile Developer', 'Android Developer', 'iOS Developer', 'Flutter Developer',
      'Security Engineer', 'Network Engineer', 'System Administrator', 'Financial Analyst', 'Risk Analyst',
      'Marketing Analyst', 'Sales Engineer', 'Giáo viên Data Analyst', 'Giảng viên Data Analyst', 'kế toán']],
    ('Frontend / Backend Developer', 'KEEP', ['FRONTEND', 'BACKEND']),
    ('Business Analyst & Data Analyst', 'KEEP', ['BUSINESS_ANALYST', 'DATA_ANALYST']),
    *[(t, 'KEEP', ['BUSINESS_ANALYST', 'QA_QC_TEST']) for t in
      ['BA kiêm Tester', 'BA / Tester', 'Business Analyst cum Tester', 'Business Analyst & Tester', 'Business Analyst kiêm Tester']],
    ('Công ty X tuyển dụng Backend / Frontend / Tester / BA / Marketing', 'OUTSIDE', None),
    ('Công ty X tuyển Frontend / Marketing / HR / Tester / Accountant', 'OUTSIDE', None),
    (None, 'NEED_DESCRIPTION', None), ('  ', 'NEED_DESCRIPTION', None),
])
def test_title_decisions(title, status, group, rules):
    title = normalize_title(title)
    result = decide_title(title, {}, set(), rules)
    expected_groups = group if isinstance(group, list) else [group] if group else []
    assert (result['classification_status'], result['role_groups']) == (status, expected_groups)
    assert result == decide_title(title, {}, set(), rules)
    if not title:
        assert result['reason'] == 'MISSING_TITLE'
        assert result['decision_source'] == 'MISSING_TITLE'


@pytest.mark.parametrize('human,status,group', [('TARGET', 'KEEP', 'DATA_ANALYST'), ('NON_TARGET', 'OUTSIDE', None),
    ('NEED_DESCRIPTION', 'NEED_DESCRIPTION', None)])
def test_authoritative_csv_mapping_overrides_rules(tmp_path, rules, human, status, group):
    path = tmp_path / 'review.csv'
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['title_normalized', 'human_decision', 'human_role_group'])
        writer.writerow(['backend developer', human, group or ''])
    labels = load_human_labels(path, 1)
    result = decide_title('backend developer', labels, set(), rules)
    assert (result['classification_status'], result['role_groups']) == (status, [group] if group else [])
    assert result['decision_source'] == 'HUMAN_REVIEW'
    assert result['matched_rule_ids'] == []


@pytest.mark.parametrize('title,human,status,groups', [
    ('frontend / backend developer', 'MULTI_ROLE', 'KEEP', ['FRONTEND', 'BACKEND']),
    ('business analyst & tester', 'MULTI_ROLE', 'KEEP', ['BUSINESS_ANALYST', 'QA_QC_TEST']),
    ('frontend / mobile developer', 'MULTI_ROLE', 'KEEP', ['FRONTEND']),
    ('java developer / engineer', 'MULTI_ROLE', 'NEED_DESCRIPTION', []),
    ('công ty x tuyển frontend / marketing / tester', 'BAD_OR_AGGREGATED_TITLE', 'OUTSIDE', []),
    ('backend developer', 'BAD_OR_AGGREGATED_TITLE', 'NEED_DESCRIPTION', []),
])
def test_human_multi_and_aggregated_mapping(tmp_path, rules, title, human, status, groups):
    path = tmp_path / 'review.csv'
    path.write_text(f'title_normalized,human_decision,human_role_group\n{title},{human},\n', encoding='utf-8')
    labels = load_human_labels(path, 1)
    result = decide_title(title, labels, set(), rules)
    assert result['classification_status'] == status
    assert result['role_groups'] == groups
    assert result['decision_source'] == 'HUMAN_REVIEW'


def test_none_vs_old_candidate_and_negation(rules):
    assert decide_title('kế toán', {}, set(), rules)['decision_source'] == 'DISCOVERY_OUTSIDE'
    assert decide_title('unresolved old title', {}, {'unresolved old title'}, rules)['classification_status'] == 'NEED_DESCRIPTION'
    assert decide_title('not a data analyst', {}, set(), rules)['classification_status'] != 'KEEP'


@pytest.mark.parametrize('decision,group', [('', ''), ('TARGET', ''), ('TARGET', 'OTHER'), ('NON_TARGET', 'BACKEND')])
def test_incomplete_or_invalid_human_labels_fail_without_repair(tmp_path, decision, group):
    path = tmp_path / 'review.csv'
    path.write_text(f'title_normalized,human_decision,human_role_group\nbackend developer,{decision},{group}\n', encoding='utf-8')
    original = path.read_bytes()
    with pytest.raises(PipelineError):
        load_human_labels(path, 1)
    assert path.read_bytes() == original


def test_streamed_output_count_identity_and_frozen_inputs(tmp_path, monkeypatch):
    data = tmp_path / 'data'
    folder = data / 'role_filter'
    (folder / 'validation').mkdir(parents=True)
    (data / 'config').mkdir()
    config = data / 'config/role_title_rules_v2.json'
    config.write_bytes((ROOT / 'data/config/role_title_rules_v2.json').read_bytes())
    records = [{'source_id': 'tinix', 'source_row_index': i, 'source_record_id': 77,
                'title_raw': title, 'title_normalized': normalize_title(title)}
               for i, title in enumerate(['Backend Developer', 'Java Developer', None, 'kế toán', 'Backend Developer',
                                          'Frontend / Backend Developer'])]
    pq.write_table(pa.Table.from_pylist(records, schema=record_schema()), folder / 'title_records.parquet')
    (folder / 'candidate_titles.jsonl').write_text('', encoding='utf-8')
    manifest = {'status': 'completed', 'total_source_rows': 6, 'sources': {'tinix': {'total_rows': 6}},
                'output_hashes': {name: file_sha256(folder / name) for name in ['title_records.parquet', 'candidate_titles.jsonl']}}
    (folder / 'summary.json').write_text(json.dumps(manifest), encoding='utf-8')
    validation = {'status': 'completed', 'phase4b1_input_hashes': {'summary.json': file_sha256(folder / 'summary.json')},
                  'rule_config_sha256': file_sha256(config), 'selection_statistics': {'total_validation_titles': 1}}
    (folder / 'validation/summary.json').write_text(json.dumps(validation), encoding='utf-8')
    human = folder / 'validation/title_rule_validation.csv'
    human.write_text('title_normalized,human_decision,human_role_group\nbackend developer,TARGET,FRONTEND\n', encoding='utf-8')
    frozen = {p: p.read_bytes() for p in folder.rglob('*') if p.is_file()}
    projected = []
    original = pq.ParquetFile.iter_batches
    def track(self, *args, **kwargs):
        projected.append(kwargs['columns'])
        return original(self, *args, **kwargs)
    monkeypatch.setattr(pq.ParquetFile, 'iter_batches', track)
    result = run_title_classification(data)
    assert projected == [TITLE_COLUMNS]
    assert result['total_records'] == sum(result['status_counts'].values()) == 6
    assert result['keep_role_counts']['FRONTEND'] == 3
    assert result['keep_role_counts']['BACKEND'] == 1
    assert result['multi_group_keep_count'] == 1
    assert sum(result['keep_role_counts'].values()) > result['status_counts']['KEEP']
    output_path = folder / 'classification/title_classification.parquet'
    output = pq.read_table(output_path).to_pylist()
    assert [{k: r[k] for k in TITLE_COLUMNS} for r in output] == records
    assert all(bool(r['role_groups']) == (r['classification_status'] == 'KEEP') for r in output)
    assert all('role_group' not in r for r in output)
    assert set(result['status_counts']) == set(STATUSES) == {'KEEP', 'OUTSIDE', 'NEED_DESCRIPTION'}
    second = run_title_classification(data)
    assert result['output_hashes'] == second['output_hashes']
    assert all(p.read_bytes() == value for p, value in frozen.items())
    assert not (data / '.phase4b3.lock').exists()
    # A changed frozen artifact must replace the old completed status with failure.
    (folder / 'candidate_titles.jsonl').write_text('{}\n', encoding='utf-8')
    with pytest.raises(PipelineError, match='hash mismatch'):
        run_title_classification(data)
    assert json.loads((folder / 'classification/summary.json').read_text(encoding='utf-8'))['status'] == 'failed'
    assert not (data / '.phase4b3.lock').exists()


def test_no_source_text_or_downstream_access():
    forbidden = {'description', 'requirements', 'job_description', 'job_industry', 'requirements_text'}
    for name in ['role_title_decisions.py', 'role_title_classification.py']:
        tree = ast.parse((ROOT / 'data_pipeline' / name).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value not in forbidden
            if isinstance(node, ast.ImportFrom):
                assert not set((node.module or '').split('.')) & {'acquisition', 'readers', 'app', 'taxonomy', 'semantic', 'cleaning', 'deduplication'}

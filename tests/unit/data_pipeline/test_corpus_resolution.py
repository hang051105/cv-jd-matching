import json
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from data_pipeline import corpus_export
from data_pipeline.corpus_resolution import resolve_description
from data_pipeline.corpus_sources import selected_source_rows, source_fields
from data_pipeline.hashing import file_sha256


@pytest.mark.parametrize('title,body,groups', [
    ('Java Developer', 'Build Spring Boot REST API services', ['BACKEND']),
    ('Developer', 'Java Python PHP C# Node.js', []),
    ('QA Engineer', 'Write test cases; Selenium automation testing', ['QA_QC_TEST']),
    ('QC Engineer', 'factory manufacturing production quality', []),
    ('System Analyst', 'requirements gathering, business process, BRD', ['BUSINESS_ANALYST']),
    ('Analyst', 'Power BI and data visualization dashboards', ['DATA_ANALYST']),
    ('Developer', 'Full stack React and Django development', ['FULLSTACK']),
    ('Developer', 'React web interface and FastAPI REST API', ['BACKEND', 'FRONTEND']),
    ('Data Engineer', 'SQL Power BI dashboard and REST API', []),
    ('Developer', 'Role: Mobile Developer\nReact and REST API integration', []),
])
def test_context_rules(title, body, groups):
    assert resolve_description(title, body, None)[0] == groups
    assert resolve_description(title, body, None) == resolve_description(title, body, None)


@pytest.mark.parametrize('body', [None, '', '  ', 123, '\x00bad', '\ufffdbad'])
def test_missing_corrupt_body(body):
    assert resolve_description('Backend Developer', body, None) == ([], 'INSUFFICIENT_TEXT')


def test_requirements_can_supply_evidence():
    assert resolve_description('Developer', None, 'FastAPI and Spring Boot')[0] == ['BACKEND']


def test_csv_selected_rows_and_projection(tmp_path):
    source = SimpleNamespace(
        id='it_job_posting',
        format='csv',
        title_field='title',
        text_fields=['description'],
        id_field=None,
    )

    path = tmp_path / 'source.csv'

    path.write_bytes(
        (
            'title,description,annotation\n'
            'outside,ignore,wrong\n'
            'selected,"raw\nHTML <p>C++</p>",wrong\n'
        ).encode('utf-8')
    )

    rows = list(selected_source_rows(path, source, {1}))

    assert rows == [
        (
            1,
            {
                'title': 'selected',
                'description': 'raw\nHTML <p>C++</p>',
            },
        )
    ]

    assert source_fields(source) == ['title', 'description']

def test_parquet_projection_and_selected_materialization(tmp_path, monkeypatch):
    source = SimpleNamespace(id='tinix', format='parquet', title_field='job_title', text_fields=['job_description', 'requirements'], id_field='id')
    path = tmp_path / 'raw.parquet'
    pq.write_table(pa.table({'id': [1, 2, 3], 'job_title': ['a', 'b', 'c'], 'job_description': ['one', 'two', 'three'],
                            'requirements': ['', '', ''], 'job_industry': ['ignore'] * 3}), path, row_group_size=1)
    original = pq.ParquetFile.iter_batches
    calls = []
    def batches(self, *args, **kwargs):
        calls.append(kwargs)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(pq.ParquetFile, 'iter_batches', batches)
    rows = list(selected_source_rows(path, source, {1}))
    assert rows == [(1, {'id': 2, 'job_title': 'b', 'job_description': 'two', 'requirements': ''})]
    assert calls[0]['row_groups'] == [1]
    assert calls[0]['columns'] == ['job_title', 'job_description', 'requirements', 'id']


def test_export_preserves_keep_resolves_only_pending_and_counts(tmp_path, monkeypatch):
    data = tmp_path / 'data'
    folder = data / 'role_filter/classification'
    folder.mkdir(parents=True)
    (data / 'config').mkdir()
    (data / 'config/sources.json').write_text('[]', encoding='utf-8')
    raw_path = data / 'raw/tinix/dataset.parquet'
    raw_path.parent.mkdir(parents=True)
    raw = pa.table({'id': [10, 11, 12, 13], 'job_title': ['Original Keep', 'Java Developer', 'Outside', 'Missing'],
                    'job_description': ['<p>untouched</p>', 'Spring Boot REST API', 'DO NOT RESOLVE', None],
                    'requirements': ['', '', '', None]})
    pq.write_table(raw, raw_path)
    source = SimpleNamespace(id='tinix', format='parquet', title_field='job_title', text_fields=['job_description', 'requirements'],
                             id_field='id', sha256=file_sha256(raw_path))
    monkeypatch.setattr(corpus_export, 'load_sources', lambda path: [source])
    records = []
    for i, (title, status, groups) in enumerate([('Original Keep', 'KEEP', ['FRONTEND']), ('Java Developer', 'NEED_DESCRIPTION', []),
                                                ('Outside', 'OUTSIDE', []), ('Missing', 'NEED_DESCRIPTION', [])]):
        records.append({'source_id': 'tinix', 'source_row_index': i, 'source_record_id': 10 + i, 'title_raw': title,
                        'classification_status': status, 'role_groups': groups, 'reason': 'original reason'})
    input_path = folder / 'title_classification.parquet'
    pq.write_table(pa.Table.from_pylist(records), input_path)
    manifest = {'status': 'completed', 'step': 'phase4b.3', 'total_records': 4,
                'status_counts': {'KEEP': 1, 'OUTSIDE': 1, 'NEED_DESCRIPTION': 2},
                'output_hashes': {'title_classification.parquet': file_sha256(input_path)}}
    (folder / 'summary.json').write_text(json.dumps(manifest), encoding='utf-8')
    original_resolver = corpus_export.resolve_description
    resolved = []
    def resolver(title, body, requirements):
        resolved.append(title)
        return original_resolver(title, body, requirements)
    monkeypatch.setattr(corpus_export, 'resolve_description', resolver)
    original_fetch = corpus_export.selected_source_rows
    fetched = []
    def fetch(path, source, indices, progress):
        assert set(indices) == {0, 1, 3}
        for index, row in original_fetch(path, source, indices, progress):
            fetched.append(index)
            yield index, row
    monkeypatch.setattr(corpus_export, 'selected_source_rows', fetch)
    result = corpus_export.run_description_resolution(data)
    assert resolved == ['Java Developer', 'Missing']
    assert fetched == [0, 1, 3]
    assert result['description_keep'] + result['description_outside'] == result['need_description_processed'] == 2
    assert result['final_keep'] == result['phase4b3_keep'] + result['description_keep'] == 2
    assert result['description_outside_reasons'] == {'INSUFFICIENT_TEXT': 1}
    selected = pq.read_table(data / 'role_filter/final/selected_jobs.parquet').to_pylist()
    assert [r['source_row_index'] for r in selected] == [0, 1]
    assert selected[0]['description'] == '<p>untouched</p>'
    assert selected[0]['role_groups'] == ['FRONTEND']
    assert selected[0]['selection_reason'] == 'original reason'
    assert [r['selection_source'] for r in selected] == ['TITLE', 'DESCRIPTION']
    assert all(r['role_groups'] for r in selected)
    assert not (data / '.phase4b4.lock').exists()
    again = corpus_export.run_description_resolution(data)
    assert again['output_hashes'] == result['output_hashes']
    assert set(p.name for p in (data / 'role_filter/final').iterdir()) == {'selected_jobs.parquet', 'summary.json', 'REPORT.md'}


def test_expanded_it_scope_requires_body_and_preserves_conflicts():
    from data_pipeline.corpus_resolution import resolve_it_scope
    cases = [
        ('AI Engineer', 'Machine learning model training with Python PyTorch', 'AI_ML'),
        ('Data Engineer', 'ETL data warehouse SQL Airflow', 'DATA_ENGINEERING'),
        ('DevOps Engineer', 'Kubernetes CI/CD deploy Docker Linux', 'DEVOPS_CLOUD_SRE'),
        ('Flutter Engineer', 'Build mobile app Flutter Dart SDK', 'MOBILE'),
        ('Security Engineer', 'SIEM threat incident SOC firewall', 'CYBERSECURITY'),
        ('IT Support', 'Windows server hardware troubleshooting cài đặt', 'INFRA_NETWORK_SUPPORT'),
        ('Unity Developer', 'Unity game engine C# programming SDK', 'GAME'),
        ('UI/UX Designer', 'Figma wireframe user experience UI UX', 'UI_UX'),
    ]
    for title, body, group in cases:
        assert resolve_it_scope(title, body, None)[0] == [group]
        assert resolve_it_scope(title, '', None)[0] == []
    assert resolve_it_scope('Flutter Engineer', 'ISTQB Postman test case regression BRD', None) == ([], 'TITLE_BODY_CONFLICT')
    assert resolve_it_scope('Chuyên viên hệ thống HR', 'Nhân sự tuyển dụng onboarding nghỉ phép', None)[0] == []
    assert resolve_it_scope('Giảng viên AI Engineer', 'Python PyTorch machine learning training', None)[1] == 'TEACHING_ROLE'


def test_occupational_scope_is_opt_in():
    from data_pipeline.role_discovery import GROUPS, IT_SCOPE_GROUPS, scope_groups
    assert len(GROUPS) == 6 and len(IT_SCOPE_GROUPS) == 14
    assert scope_groups({}) == GROUPS
    assert scope_groups({'role_scope_groups': list(IT_SCOPE_GROUPS)}) == IT_SCOPE_GROUPS

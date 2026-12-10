import copy
import json

import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.corpus_text import clean_text, clean_record
from data_pipeline.corpus_duplicates import canonical_key, exact_dedup, near_duplicates
from data_pipeline.corpus_clean_export import run_clean_dedup
from data_pipeline.hashing import file_sha256


def record(source='tinix', index=0, title='Developer', body='Build REST API', groups=None):
    return {'source_id': source, 'source_row_index': index, 'source_record_id': 12,
            'title': title, 'description': body, 'requirements': None,
            'role_groups': groups or ['BACKEND'], 'selection_source': 'TITLE', 'selection_reason': 'original'}


def test_cleaning_structure_entities_unicode_and_technical_punctuation():
    value = '  Ye\u0302u cầu\r\n\r\n- Java\r\n- Spring Boot\r\n- PostgreSQL  '
    assert clean_text(value) == 'Yêu cầu\n\n- Java\n- Spring Boot\n- PostgreSQL'
    html = '<p>Tiếng Việt&nbsp;&amp; APIs</p><p>C++<br>C# .NET Node.js ASP.NET CI/CD QA/QC</p><ul><li>Java</li><li>Python</li></ul>'
    text = clean_text(html)
    assert 'Tiếng Việt & APIs' in text
    assert '\n\n' in text and 'Java\n' in text
    assert all(token in text for token in ['C++', 'C#', '.NET', 'Node.js', 'ASP.NET', 'CI/CD', 'QA/QC'])
    assert '<p>' not in text and '<li>' not in text
    assert clean_text('  A\t B\x00\n\n\n\n\nC ') == 'A B\n\n\nC'


def test_raw_fields_and_field_boundaries_unchanged():
    raw = record(body='<p>C++ &amp; .NET</p>')
    original = copy.deepcopy(raw)
    row = clean_record(raw)
    assert raw == original
    for field in ('title', 'description', 'requirements'):
        assert row[field + '_raw'] == raw[field]
    assert '[TITLE]\nDeveloper\n\n[DESCRIPTION]' in row['content_clean']
    left, right = record(body='a b'), record(body='a')
    right['requirements'] = 'b'
    assert clean_record(left)['content_hash'] != clean_record(right)['content_hash']


def test_case_whitespace_roles_and_source_do_not_affect_hash():
    a = clean_record(record(body='Build   REST\nAPI'))
    b = clean_record(record('vietjobs', 9, title='DEVELOPER', body='build rest api', groups=['FRONTEND']))
    assert a['content_hash'] == b['content_hash']
    canonical, mapping = exact_dedup([a, b])
    assert len(canonical) == 1 and len(mapping) == 2
    assert canonical[0]['duplicate_count'] == 2
    assert canonical[0]['role_groups'] == ['BACKEND', 'FRONTEND']
    assert {m['member_source_id'] for m in mapping} == {'tinix', 'vietjobs'}
    assert sum(m['is_canonical'] for m in mapping) == 1
    assert exact_dedup([b, a]) == (canonical, mapping)
    assert canonical[0]['job_id'] == 'jd_' + a['content_hash']


def test_canonical_preference_order():
    base = clean_record(record())
    more_fields = {**base, 'requirements_clean': 'x'}
    longer = {**base, 'description_clean': 'x' * 100}
    earlier_source = {**base, 'source_id': 'a'}
    earlier_row = {**base, 'source_row_index': -1}
    assert canonical_key(more_fields) < canonical_key(longer)
    assert canonical_key(longer) < canonical_key(base)
    assert canonical_key(earlier_source) < canonical_key(base)
    assert canonical_key(earlier_row) < canonical_key(base)


def test_near_pairs_report_only_unique_and_deterministic():
    rows = [clean_record(record(index=i, body='Develop Java Spring REST APIs and PostgreSQL services ' + tail))
            for i, tail in enumerate(['for customers', 'for clients', 'with dashboards'])]
    canonical, _ = exact_dedup(rows)
    original = copy.deepcopy(canonical)
    pairs = near_duplicates(canonical, threshold=0.2)
    assert pairs
    assert canonical == original
    assert pairs == near_duplicates(list(reversed(canonical)), threshold=0.2)
    keys = [(p['job_id_a'], p['job_id_b']) for p in pairs]
    assert len(keys) == len(set(keys))
    assert all(a < b for a, b in keys)
    assert len(canonical) == 3


def test_export_invariants_provenance_and_outputs(tmp_path):
    data = tmp_path / 'data'
    folder = data / 'role_filter/final'
    folder.mkdir(parents=True)
    records = [record(), record('vietjobs', 4, title='DEVELOPER', body='build rest api', groups=['FRONTEND']),
               record(index=5, body='Develop REST API services')]
    path = folder / 'selected_jobs.parquet'
    # Avoid an all-null inferred requirements type in this fixture.
    records[2]['requirements'] = 'C++'
    pq.write_table(pa.Table.from_pylist(records), path)
    manifest = {'status': 'completed', 'step': 'phase4b.4', 'final_keep': 3,
                'output_hashes': {'selected_jobs.parquet': file_sha256(path)}}
    (folder / 'summary.json').write_text(json.dumps(manifest), encoding='utf-8')
    original = path.read_bytes()
    summary = run_clean_dedup(data, expected_rows=3, threshold=0.2)
    assert summary['input_rows'] == summary['cleaned_rows'] == 3
    assert summary['exact_duplicate_records'] == 1
    assert summary['unique_jobs_after_exact_dedup'] == 2
    assert summary['exact_duplicate_groups'] == summary['cross_source_exact_duplicate_groups'] == 1
    output = data / 'corpus'
    clean = pq.read_table(output / 'cleaned_jobs.parquet').to_pylist()
    mapping = pq.read_table(output / 'exact_duplicate_groups.parquet').to_pylist()
    assert len(clean) == len({r['content_hash'] for r in clean}) == len({r['job_id'] for r in clean}) == 2
    assert len(mapping) == 3
    assert {(r['member_source_id'], r['member_source_row_index']) for r in mapping} == {(r['source_id'], r['source_row_index']) for r in records}
    assert sum(r['duplicate_count'] for r in clean) == 3
    assert path.read_bytes() == original
    second = run_clean_dedup(data, expected_rows=3, threshold=1.0)
    assert second['unique_jobs_after_exact_dedup'] == 2
    assert second['output_hashes']['cleaned_jobs.parquet'] == summary['output_hashes']['cleaned_jobs.parquet']
    assert set(p.name for p in output.iterdir()) == {'cleaned_jobs.parquet', 'exact_duplicate_groups.parquet', 'near_duplicate_candidates.parquet', 'summary.json', 'REPORT.md'}
    assert 'Near duplicates are report-only and were not merged.' in (output / 'REPORT.md').read_text(encoding='utf-8')


def test_cli_old_commands_and_new_dispatch(monkeypatch, tmp_path):
    from data_pipeline import __main__ as cli
    from data_pipeline import corpus_export, corpus_clean_export, role_inventory, role_rule_validation, role_title_classification
    calls = []
    def capture(label):
        return lambda *args, **kwargs: calls.append(label)
    monkeypatch.setattr(cli, 'run_inspection', capture('inspect'))
    monkeypatch.setattr(role_inventory, 'run_role_inventory', capture('role-inventory'))
    monkeypatch.setattr(role_rule_validation, 'run_role_rule_validation', capture('role-rule-validation'))
    monkeypatch.setattr(role_title_classification, 'run_title_classification', capture('role-classify-titles'))
    monkeypatch.setattr(corpus_export, 'run_description_resolution', capture('role-resolve-descriptions'))
    monkeypatch.setattr(corpus_clean_export, 'run_clean_dedup', capture('clean-dedup-corpus'))
    commands = ['inspect', 'role-inventory', 'role-rule-validation', 'role-classify-titles', 'role-resolve-descriptions', 'clean-dedup-corpus']
    for command in commands:
        cli.main([command, '--data-dir', str(tmp_path)])
    assert calls == commands


def test_exact_dedup_retains_expanded_role_union():
    from data_pipeline.role_discovery import IT_SCOPE_GROUPS
    a = clean_record(record(groups=['MOBILE']))
    b = clean_record(record('vietjobs', 3, groups=['GAME']))
    canonical, mapping = exact_dedup([a, b], IT_SCOPE_GROUPS)
    assert canonical[0]['role_groups'] == ['MOBILE', 'GAME']
    assert len(mapping) == 2
    import pytest
    with pytest.raises(ValueError, match='Unknown occupational'):
        exact_dedup([a, b])

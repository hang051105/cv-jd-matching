"""Phase 4C: clean selected input, preserve exact-member lineage, report near pairs."""

import json
import os
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from .corpus_text import clean_record, FIELDS
from .corpus_duplicates import exact_dedup, near_duplicates, NEAR_THRESHOLD
from .errors import PipelineError
from .hashing import file_sha256, code_fingerprint
from .reporting import atomic_json, atomic_text, recorded_at
from .role_discovery import GROUPS, scope_groups


def output_schemas():
    import pyarrow as pa

    canonical = pa.schema([('job_id', pa.string()), ('source_id', pa.string()), ('source_row_index', pa.int64()),
                           ('source_record_id', pa.int64()),
                           *[(f + suffix, pa.string()) for f in FIELDS for suffix in ('_raw', '_clean')],
                           ('content_clean', pa.string()), ('content_hash', pa.string()), ('dedup_text', pa.string()),
                           ('role_groups', pa.list_(pa.string())), ('selection_source', pa.string()),
                           ('selection_reason', pa.string()), ('duplicate_count', pa.int64())])
    mapping = pa.schema([('content_hash', pa.string()), ('canonical_job_id', pa.string()),
                         ('member_source_id', pa.string()), ('member_source_row_index', pa.int64()),
                         ('member_source_record_id', pa.int64()), ('is_canonical', pa.bool_()), ('duplicate_group_size', pa.int64()),
                         ('member_role_groups', pa.list_(pa.string())), ('member_selection_source', pa.string()),
                         ('member_selection_reason', pa.string())])
    near = pa.schema([('job_id_a', pa.string()), ('job_id_b', pa.string()), ('similarity', pa.float64()),
                      ('source_id_a', pa.string()), ('source_id_b', pa.string()), ('title_a', pa.string()), ('title_b', pa.string())])
    return canonical, mapping, near


def run_clean_dedup(data, *, threshold=NEAR_THRESHOLD, progress=lambda message: None, expected_rows=None):
    import pyarrow as pa
    import pyarrow.parquet as pq

    if not 0 < threshold <= 1:
        raise PipelineError('Threshold must be in (0, 1]')
    data = Path(data).resolve()
    destination = data / 'corpus'
    summary_path = destination / 'summary.json'
    lock = data / '.phase4c.lock'
    try:
        stream = lock.open('x', encoding='utf-8')
    except FileExistsError as exc:
        raise PipelineError(f'Existing Phase 4C lock: {lock}') from exc
    try:
        with stream:
            stream.write(f'pid={os.getpid()}\n')
        atomic_json(summary_path, {'status': 'running', 'step': 'phase4c', 'recorded_at': recorded_at()})
        source = data / 'role_filter/final/selected_jobs.parquet'
        manifest_path = source.parent / 'summary.json'
        input_hash, manifest_hash = file_sha256(source), file_sha256(manifest_path)
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        groups = scope_groups(manifest)
        if expected_rows is None:
            expected_rows = manifest.get('final_keep')
        if type(expected_rows) is not int or expected_rows <= 0:
            raise PipelineError('Invalid selected record count')
        if manifest.get('status') != 'completed' or manifest.get('step') != 'phase4b.4' or manifest.get('final_keep') != expected_rows:
            raise PipelineError(f'Expected completed Phase 4B with {expected_rows} selected records')
        if manifest['output_hashes']['selected_jobs.parquet'] != input_hash:
            raise PipelineError('Selected corpus hash mismatch')
        fields = ['source_id', 'source_row_index', 'source_record_id', 'title', 'description', 'requirements',
                  'role_groups', 'selection_source', 'selection_reason']
        cleaned, identities = [], set()
        progress('[4C] cleaning selected corpus fields...')
        with pq.ParquetFile(source) as parquet:
            if parquet.metadata.num_rows != expected_rows or not set(fields) <= set(parquet.schema_arrow.names):
                raise PipelineError('Selected corpus schema/count mismatch')
            for batch in parquet.iter_batches(batch_size=512, columns=fields):
                for row in batch.to_pylist():
                    identity = row['source_id'], row['source_row_index']
                    if identity in identities or not isinstance(identity[0], str) or type(identity[1]) is not int or identity[1] < 0:
                        raise PipelineError('Invalid or duplicate source-row identity')
                    identities.add(identity)
                    if not row['role_groups'] or any(g not in groups for g in row['role_groups']):
                        raise PipelineError('Invalid selected role groups')
                    cleaned.append(clean_record(row))
                progress(f'[4C] {len(cleaned):,}/{expected_rows:,} records cleaned')
        canonical, mapping = exact_dedup(cleaned, groups)
        if (len(mapping) != expected_rows or len(cleaned) != expected_rows
                or {(m['member_source_id'], m['member_source_row_index']) for m in mapping} != identities
                or len({r['job_id'] for r in canonical}) != len(canonical)
                or len({r['content_hash'] for r in canonical}) != len(canonical)
                or sum(r['duplicate_count'] for r in canonical) != expected_rows
                or sum(m['is_canonical'] for m in mapping) != len(canonical)):
            raise PipelineError('Exact dedup invariant failure')
        schemas = output_schemas()
        with TemporaryDirectory(prefix='.clean-', dir=destination) as temporary:
            stage = Path(temporary)
            # Write canonical corpus before near analysis, which never edits it.
            pq.write_table(pa.Table.from_pylist(canonical, schema=schemas[0]), stage / 'cleaned_jobs.parquet')
            pq.write_table(pa.Table.from_pylist(mapping, schema=schemas[1]), stage / 'exact_duplicate_groups.parquet')
            pairs = near_duplicates(canonical, threshold, progress)
            pq.write_table(pa.Table.from_pylist(pairs, schema=schemas[2]), stage / 'near_duplicate_candidates.parquet')
            counts = Counter(r['source_id'] for r in canonical)
            role_counts = Counter(g for r in canonical for g in r['role_groups'])
            member_sources = {}
            for member in mapping:
                member_sources.setdefault(member['content_hash'], set()).add(member['member_source_id'])
            summary = {'status': 'completed', 'step': 'phase4c', 'recorded_at': recorded_at(),
                       'role_scope_groups': list(groups), 'input_rows': expected_rows, 'cleaned_rows': len(cleaned),
                       'exact_duplicate_groups': sum(r['duplicate_count'] > 1 for r in canonical),
                       'exact_duplicate_records': expected_rows - len(canonical),
                       'exact_duplicate_records_definition': 'Removed non-canonical members, excluding retained representatives.',
                       'unique_jobs_after_exact_dedup': len(canonical),
                       'cross_source_exact_duplicate_groups': sum(len(s) > 1 for s in member_sources.values()),
                       'near_duplicate_candidate_pairs': len(pairs), 'near_duplicate_threshold': threshold,
                       'near_method': 'char_wb TF-IDF 3-5 grams; sublinear_tf; L2; sparse block cosine',
                       'source_counts': dict(sorted(counts.items())), 'role_counts': {g: role_counts[g] for g in groups},
                       'input_hashes': {'selected_jobs.parquet': input_hash, 'summary.json': manifest_hash},
                       'code_fingerprint': code_fingerprint(),
                       'dedup_representation': 'UTF-8 compact JSON array [title,description,requirements]; NFKC/casefold/collapsed whitespace; null treated as empty.',
                       'near_policy': 'Near duplicates are report-only and were not merged.'}
            lines = ['# Phase 4C — Cleaning & Deduplication', '', summary['near_policy'], '']
            for key in ('input_rows', 'cleaned_rows', 'exact_duplicate_groups', 'exact_duplicate_records',
                        'unique_jobs_after_exact_dedup', 'cross_source_exact_duplicate_groups', 'near_duplicate_candidate_pairs', 'near_duplicate_threshold'):
                lines.append(f'- {key}: {summary[key]}')
            lines += ['', 'exact_duplicate_records counts removed members, not retained representatives.',
                      'Each input row appears once in the exact mapping, including singleton groups.',
                      'Canonical source breakdown uses the winning member; mapping retains all sources and selection metadata.',
                      'Raw fields are unchanged; clean fields retain case, accents, punctuation and paragraph boundaries.',
                      'Dedup representation: ' + summary['dedup_representation'],
                      'Canonical preference: nonempty fields DESC, clean length DESC, source_id ASC, source_row_index ASC.',
                      'Role counts can exceed canonical count. Near candidates do not block Phase 4D.']
            for key in ('source_counts', 'role_counts'):
                lines += ['', '## ' + key, '', *[f'- {k}: {v}' for k, v in summary[key].items()]]
            atomic_text(stage / 'REPORT.md', '\n'.join(lines) + '\n')
            if file_sha256(source) != input_hash or file_sha256(manifest_path) != manifest_hash:
                raise PipelineError('Input changed during cleaning')
            names = ('cleaned_jobs.parquet', 'exact_duplicate_groups.parquet', 'near_duplicate_candidates.parquet', 'REPORT.md')
            summary['output_hashes'] = {name: file_sha256(stage / name) for name in names}
            for name in names:
                os.replace(stage / name, destination / name)
            atomic_json(summary_path, summary)
        progress('[4C] completed')
        return summary
    except BaseException as exc:
        atomic_json(summary_path, {'status': 'interrupted' if isinstance(exc, (KeyboardInterrupt, SystemExit)) else 'failed',
                                   'step': 'phase4c', 'recorded_at': recorded_at(), 'error': str(exc)})
        raise
    finally:
        lock.unlink(missing_ok=True)

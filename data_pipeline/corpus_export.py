"""Resolve pending title decisions and export the final raw selected corpus."""

import json
import os
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import load_sources
from .corpus_resolution import resolve_description
from .corpus_sources import selected_source_rows
from .errors import PipelineError
from .hashing import file_sha256, code_fingerprint
from .reporting import atomic_json, atomic_text, recorded_at
from .role_discovery import GROUPS


def selected_record(record, raw, source):
    title = raw.get(source.title_field)
    if title != record['title_raw'] or (source.id_field and raw.get(source.id_field) != record['source_record_id']):
        raise PipelineError(f"Source provenance mismatch: {source.id}/{record['source_row_index']}")
    description = raw.get(source.text_fields[0])
    requirements = raw.get(source.text_fields[1]) if len(source.text_fields) > 1 else None
    if record['classification_status'] == 'KEEP':
        groups, reason, origin = record['role_groups'], record['reason'], 'TITLE'
    else:
        groups, reason = resolve_description(title, description, requirements)
        origin = 'DESCRIPTION'
    if not groups:
        return None, reason
    if any(g not in GROUPS for g in groups):
        raise PipelineError('Invalid target groups')
    # Non-string body values on retained TITLE records are not silently repaired.
    if any(v is not None and not isinstance(v, str) for v in (title, description, requirements)):
        raise PipelineError('Retained title record contains an invalid raw text type')
    return {**{key: record[key] for key in ('source_id', 'source_row_index', 'source_record_id')},
            'title': title, 'description': description, 'requirements': requirements,
            'role_groups': groups, 'selection_source': origin, 'selection_reason': reason}, reason


def run_description_resolution(data, *, progress=lambda message: None):
    import pyarrow as pa
    import pyarrow.parquet as pq

    data = Path(data).resolve()
    output = data / 'role_filter/final'
    summary_path = output / 'summary.json'
    lock = data / '.phase4b4.lock'
    try:
        lock_stream = lock.open('x', encoding='utf-8')
    except FileExistsError as exc:
        raise PipelineError(f'Existing resolution lock: {lock}') from exc
    try:
        with lock_stream:
            lock_stream.write(f'pid={os.getpid()}\n')
        atomic_json(summary_path, {'status': 'running', 'step': 'phase4b.4', 'recorded_at': recorded_at()})
        folder = data / 'role_filter/classification'
        manifest_path = folder / 'summary.json'
        input_path = folder / 'title_classification.parquet'
        config_path = data / 'config/sources.json'
        hashes = {str(path.relative_to(data)): file_sha256(path) for path in (manifest_path, input_path, config_path)}
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest.get('status') != 'completed' or manifest.get('step') != 'phase4b.3':
            raise PipelineError('Completed Phase 4B.3 required')
        if file_sha256(input_path) != manifest['output_hashes']['title_classification.parquet']:
            raise PipelineError('Classification hash mismatch')
        sources = load_sources(config_path)
        requested = {s.id: {} for s in sources}
        statuses, next_row = Counter(), dict.fromkeys(requested, 0)
        progress('[4B.4] loading KEEP and NEED_DESCRIPTION provenance...')
        with pq.ParquetFile(input_path) as parquet:
            for batch in parquet.iter_batches(batch_size=16384, columns=['source_id', 'source_row_index', 'source_record_id', 'title_raw', 'classification_status', 'role_groups', 'reason']):
                for row in batch.to_pylist():
                    sid, index, status = row['source_id'], row['source_row_index'], row['classification_status']
                    if sid not in requested or index != next_row[sid] or status not in {'KEEP', 'OUTSIDE', 'NEED_DESCRIPTION'}:
                        raise PipelineError('Invalid classification identity/status')
                    next_row[sid] += 1
                    groups = row['role_groups']
                    if not isinstance(groups, list) or any(g not in GROUPS for g in groups) or len(groups) != len(set(groups)) or bool(groups) != (status == 'KEEP'):
                        raise PipelineError('Invalid classification group invariant')
                    statuses[status] += 1
                    if status != 'OUTSIDE':
                        requested[sid][index] = row
        if sum(statuses.values()) != manifest['total_records'] or any(statuses[s] != manifest['status_counts'][s] for s in ('KEEP', 'OUTSIDE', 'NEED_DESCRIPTION')):
            raise PipelineError('Classification counts differ from manifest')
        schema = pa.schema([('source_id', pa.string()), ('source_row_index', pa.int64()), ('source_record_id', pa.int64()),
                            ('title', pa.string()), ('description', pa.string()), ('requirements', pa.string()),
                            ('role_groups', pa.list_(pa.string())), ('selection_source', pa.string()), ('selection_reason', pa.string())])
        role_counts, source_counts, origins, outside_reasons = Counter(), Counter(), Counter(), Counter()
        processed = 0
        with TemporaryDirectory(prefix='.final-', dir=output) as temporary:
            stage = Path(temporary)
            with pq.ParquetWriter(stage / 'selected_jobs.parquet', schema) as writer:
                for source in sources:
                    rows = requested[source.id]
                    if not rows:
                        continue
                    path = data / 'raw' / source.id / ('dataset.' + source.format)
                    progress(f'[4B.4] {source.id}: verifying frozen raw bytes...')
                    actual = file_sha256(path, progress=progress)
                    if actual != source.sha256:
                        raise PipelineError(f'{source.id}: frozen raw hash mismatch')
                    hashes[str(path.relative_to(data))] = actual
                    seen, buffer = set(), []
                    for index, raw in selected_source_rows(path, source, rows, progress):
                        if index in seen or index not in rows:
                            raise PipelineError('Unexpected/duplicate source row')
                        seen.add(index)
                        record = rows[index]
                        selected, reason = selected_record(record, raw, source)
                        if record['classification_status'] == 'NEED_DESCRIPTION':
                            processed += 1
                            if selected is None:
                                outside_reasons[reason] += 1
                        if selected is not None:
                            buffer.append(selected)
                            role_counts.update(selected['role_groups'])
                            source_counts[source.id] += 1
                            origins[selected['selection_source']] += 1
                        if len(buffer) >= 512:
                            writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
                            buffer.clear()
                    if seen != set(rows):
                        raise PipelineError(f'{source.id}: requested source rows missing')
                    if buffer:
                        writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
            if processed != statuses['NEED_DESCRIPTION'] or origins['TITLE'] != statuses['KEEP'] or origins['DESCRIPTION'] + sum(outside_reasons.values()) != processed:
                raise PipelineError('Final corpus count invariant failed')
            for name, expected_hash in hashes.items():
                if file_sha256(data / name) != expected_hash:
                    raise PipelineError(f'Input changed during export: {name}')
            summary = {'status': 'completed', 'step': 'phase4b.4', 'recorded_at': recorded_at(),
                       'total_source_records': sum(statuses.values()), 'phase4b3_keep': statuses['KEEP'],
                       'need_description_processed': processed, 'description_keep': origins['DESCRIPTION'],
                       'description_outside': sum(outside_reasons.values()), 'final_keep': sum(origins.values()),
                       'role_counts': {g: role_counts[g] for g in GROUPS},
                       'source_counts': {s.id: source_counts[s.id] for s in sources},
                       'selection_source_counts': {k: origins[k] for k in ('TITLE', 'DESCRIPTION')},
                       'description_outside_reasons': dict(sorted(outside_reasons.items())),
                       'input_hashes': hashes, 'code_fingerprint': code_fingerprint()}
            lines = ['# Phase 4B — Final selected corpus', '']
            for key in ('total_source_records', 'phase4b3_keep', 'need_description_processed', 'description_keep', 'description_outside', 'final_keep'):
                lines.append(f'- {key}: {summary[key]}')
            for key in ('role_counts', 'source_counts', 'selection_source_counts', 'description_outside_reasons'):
                lines += ['', '## ' + key, '', *[f'- {k}: {v}' for k, v in summary[key].items()]]
            lines += ['', 'Role totals may exceed final_keep for multi-group records.',
                      'Raw fields preserved. No cleaning, deduplication or taxonomy mining.',
                      'CSV traversal and Parquet page decoding may touch surrounding bytes; only requested rows are materialized for resolution/export.']
            atomic_text(stage / 'REPORT.md', '\n'.join(lines) + '\n')
            names = ('selected_jobs.parquet', 'REPORT.md')
            summary['output_hashes'] = {name: file_sha256(stage / name) for name in names}
            for name in names:
                os.replace(stage / name, output / name)
            atomic_json(summary_path, summary)
        progress('[4B.4] completed')
        return summary
    except BaseException as exc:
        atomic_json(summary_path, {'status': 'interrupted' if isinstance(exc, (KeyboardInterrupt, SystemExit)) else 'failed',
                                   'step': 'phase4b.4', 'error': str(exc), 'recorded_at': recorded_at()})
        raise
    finally:
        lock.unlink(missing_ok=True)



def run_it_scope_expansion(base_data, data, *, progress=lambda message: None):
    """Preserve the six-role selection; add title/body-supported IT occupations."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    from .corpus_resolution import it_title_candidates, resolve_it_scope
    from .role_discovery import IT_SCOPE_GROUPS

    base, data = Path(base_data).resolve(), Path(data).resolve()
    if data == base or base in data.parents and data.name in ('role_filter', 'corpus'):
        raise PipelineError('Expansion must use a separate output directory')
    destination = data / 'role_filter/final'
    destination.mkdir(parents=True, exist_ok=True)
    (data / 'corpus').mkdir(exist_ok=True)
    inputs = [base / 'role_filter/final/selected_jobs.parquet', base / 'role_filter/final/summary.json',
              base / 'role_filter/title_records.parquet', base / 'role_filter/summary.json', base / 'config/sources.json']
    hashes = {str(p.relative_to(base)): file_sha256(p) for p in inputs}
    baseline_manifest = json.loads(inputs[1].read_text(encoding='utf-8'))
    inventory_manifest = json.loads(inputs[3].read_text(encoding='utf-8'))
    for manifest, name, path in ((baseline_manifest, 'selected_jobs.parquet', inputs[0]),
                                 (inventory_manifest, 'title_records.parquet', inputs[2])):
        if manifest.get('status') != 'completed' or manifest.get('output_hashes', {}).get(name) != file_sha256(path):
            raise PipelineError('Baseline/inventory is incomplete or hash mismatched')
    lock = data / '.it-scope.lock'
    try:
        stream = lock.open('x', encoding='utf-8')
    except FileExistsError as exc:
        raise PipelineError('Expansion already running') from exc
    try:
        stream.close()
        baseline_table = pq.read_table(inputs[0])
        records = {(r['source_id'], r['source_row_index']): r for r in baseline_table.to_pylist()}
        if len(records) != baseline_manifest['final_keep']:
            raise PipelineError('Baseline identities/count mismatch')
        baseline_count = len(records)
        candidates, scanned = {}, 0
        with pq.ParquetFile(inputs[2]) as parquet:
            for batch in parquet.iter_batches(batch_size=4096):
                for row in batch.to_pylist():
                    scanned += 1
                    if it_title_candidates(row['title_raw']):
                        candidates.setdefault(row['source_id'], {})[row['source_row_index']] = row
        pending, confirmed = [], Counter()
        source_hashes = {}
        for source in load_sources(inputs[4]):
            raw_path = base / 'raw' / source.id / ('dataset.csv' if source.format == 'csv' else 'dataset.parquet')
            if file_sha256(raw_path) != source.sha256:
                raise PipelineError('Raw source hash mismatch: ' + source.id)
            source_hashes[source.id] = source.sha256
            picks = candidates.get(source.id, {})
            seen = set()
            progress(f'[IT scope] {source.id}: {len(picks):,} candidate JD bodies')
            for index, raw in selected_source_rows(raw_path, source, set(picks), progress=progress):
                seen.add(index)
                reference = picks[index]
                title = raw.get(source.title_field)
                if title != reference['title_raw'] or source.id_field and raw.get(source.id_field) != reference['source_record_id']:
                    raise PipelineError('Raw identity/title mismatch')
                description = raw.get(source.text_fields[0])
                requirements = raw.get(source.text_fields[1]) if len(source.text_fields) > 1 else None
                groups, reason = resolve_it_scope(title, description, requirements)
                requested = it_title_candidates(title)
                if set(groups) != set(requested):
                    pending.append({'source_id': source.id, 'source_row_index': index, 'title': title,
                                    'candidate_groups': requested, 'confirmed_groups': groups, 'reason': reason})
                identity = source.id, index
                if groups:
                    confirmed.update(groups)
                    if identity in records:
                        record = records[identity]
                        if (record['title'], record['description'], record['requirements']) != (title, description, requirements):
                            raise PipelineError('Baseline raw fields disagree with source')
                        union = set(record['role_groups']) | set(groups)
                        record['role_groups'] = [g for g in IT_SCOPE_GROUPS if g in union]
                    else:
                        records[identity] = {key: reference[key] for key in ('source_id', 'source_row_index', 'source_record_id')}
                        records[identity].update(title=title, description=description, requirements=requirements,
                                                 role_groups=groups, selection_source='IT_SCOPE_RULE', selection_reason=reason)
            if seen != set(picks) or file_sha256(raw_path) != source.sha256:
                raise PipelineError('Missing candidate records or source changed')
        rows = [records[key] for key in sorted(records)]
        review_schema = pa.schema([('source_id', pa.string()), ('source_row_index', pa.int64()), ('title', pa.string()),
                                  ('candidate_groups', pa.list_(pa.string())), ('confirmed_groups', pa.list_(pa.string())), ('reason', pa.string())])
        with TemporaryDirectory(prefix='.scope-', dir=destination) as temporary:
            stage = Path(temporary)
            pq.write_table(pa.Table.from_pylist(rows, schema=baseline_table.schema), stage / 'selected_jobs.parquet')
            pq.write_table(pa.Table.from_pylist(pending, schema=review_schema), stage / 'scope_review.parquet')
            summary = {'status': 'completed', 'step': 'phase4b.4', 'scope_version': 'it_scope_v2',
                       'recorded_at': recorded_at(), 'role_scope_groups': list(IT_SCOPE_GROUPS),
                       'title_records_scanned': scanned, 'candidate_records': sum(map(len, candidates.values())),
                       'baseline_records': baseline_count, 'added_records': len(rows) - baseline_count,
                       'final_keep': len(rows), 'pending_review_records': len(pending),
                       'pending_reason_counts': dict(Counter(r['reason'] for r in pending)),
                       'confirmed_new_role_counts': dict(confirmed),
                       'role_counts': dict(Counter(g for r in rows for g in r['role_groups'])),
                       'source_counts': dict(Counter(r['source_id'] for r in rows)),
                       'input_hashes': hashes, 'raw_source_hashes': source_hashes, 'code_fingerprint': code_fingerprint(),
                       'policy': 'Rule-confirmed occupational scope, not human gold labels. Partial/unconfirmed groups held for review; baseline selections preserved.'}
            for p in inputs:
                if file_sha256(p) != hashes[str(p.relative_to(base))]:
                    raise PipelineError('Baseline input changed during expansion')
            summary['output_hashes'] = {name: file_sha256(stage / name) for name in ('selected_jobs.parquet', 'scope_review.parquet')}
            for name in summary['output_hashes']:
                os.replace(stage / name, destination / name)
            atomic_json(destination / 'summary.json', summary)
        progress(f'[IT scope] selected {len(rows):,}; added {len(rows)-baseline_count:,}; pending {len(pending):,}')
        return summary
    finally:
        lock.unlink(missing_ok=True)

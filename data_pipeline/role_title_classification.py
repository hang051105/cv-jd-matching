"""Stream the frozen title-record artifact into one classification per row."""

import json
import os
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .errors import PipelineError
from .hashing import code_fingerprint, file_sha256
from .reporting import atomic_json, atomic_text, recorded_at
from .role_discovery import GROUPS
from .role_rule_proposals import load_proposed_rules
from .role_title_decisions import STATUSES, DECISION_SOURCES, classification_rules, decide_title, load_human_labels
from .role_validation_inputs import jsonl

TITLE_COLUMNS = ['source_id', 'source_row_index', 'source_record_id', 'title_raw', 'title_normalized']


@contextmanager
def classification_lock(data):
    lock = data / '.phase4b3.lock'
    try:
        stream = lock.open('x', encoding='utf-8')
    except FileExistsError as exc:
        raise PipelineError(f'Classification lock exists: {lock}') from exc
    try:
        with stream:
            stream.write(f'pid={os.getpid()}\n')
        yield
    finally:
        lock.unlink(missing_ok=True)


def classification_report(summary):
    lines = ['# Phase 4B.3 — Full title classification', '', f"Total records: {summary['total_records']}", '',
             'Title only. Human labels take precedence. No source text fallback.', '']
    for name in ('status_counts', 'keep_role_counts', 'decision_source_counts'):
        lines += [f'## {name}', '', '| Value | Records |', '|---|---:|']
        lines += [f'| {key} | {value} |' for key, value in summary[name].items()]
        lines.append('')
    lines += ['## Counts by source', '', '| Source | Total | ' + ' | '.join(STATUSES) + ' |',
              '|---|---:|' + '---:|' * len(STATUSES)]
    for source, counts in summary['counts_by_source'].items():
        lines.append('| ' + source + ' | ' + str(sum(counts.values())) + ' | ' + ' | '.join(str(counts[s]) for s in STATUSES) + ' |')
    lines += ['', f"Multi-group KEEP records: {summary['multi_group_keep_count']}",
              'Role-group totals may exceed KEEP records because a record can belong to multiple groups.',
              'Status sum equals input record count; KEEP has at least one target group; other records have empty lists.',
              'Phase 4B.4 remains gated on user review of these counts.']
    return '\n'.join(lines) + '\n'


def run_title_classification(data, *, progress=lambda message: None):
    import pyarrow as pa
    import pyarrow.parquet as pq

    data = Path(data).resolve()
    folder = data / 'role_filter'
    destination = folder / 'classification'
    summary_path = destination / 'summary.json'
    with classification_lock(data):
        try:
            atomic_json(summary_path, {'status': 'running', 'step': 'phase4b.3', 'recorded_at': recorded_at()})
            progress('[4B.3] verifying title artifacts and human labels...')
            paths = {'phase4b1_summary': folder / 'summary.json', 'phase4b2_summary': folder / 'validation/summary.json',
                     'title_records': folder / 'title_records.parquet', 'candidates': folder / 'candidate_titles.jsonl',
                     'human_review': folder / 'validation/title_rule_validation.csv',
                     'rules': data / 'config/role_title_rules_v2.json'}
            hashes = {name: file_sha256(path) for name, path in paths.items()}
            manifest = json.loads(paths['phase4b1_summary'].read_text(encoding='utf-8'))
            validation = json.loads(paths['phase4b2_summary'].read_text(encoding='utf-8'))
            if manifest.get('status') != 'completed' or validation.get('status') != 'completed':
                raise PipelineError('Completed Phase 4B.1/4B.2 manifests required')
            for name, artifact in [('title_records', 'title_records.parquet'), ('candidates', 'candidate_titles.jsonl')]:
                if hashes[name] != manifest['output_hashes'][artifact]:
                    raise PipelineError(f'Frozen input hash mismatch: {artifact}')
            if (validation['phase4b1_input_hashes']['summary.json'] != hashes['phase4b1_summary']
                    or validation['rule_config_sha256'] != hashes['rules']):
                raise PipelineError('Phase 4B.2 lineage or rule hash mismatch')
            # The review CSV has intentionally changed since generation: hash its
            # labelled bytes now, never compare against the original blank CSV hash.
            labels = load_human_labels(paths['human_review'], validation['selection_statistics']['total_validation_titles'])
            candidates = {row['title_normalized'] for row in jsonl(paths['candidates'])}
            _, base_rules = load_proposed_rules(paths['rules'])
            rules = classification_rules(base_rules)
            statuses, roles, decisions = Counter(), Counter(), Counter()
            multi_group_keep_count = 0
            per_source = {source: Counter() for source in manifest['sources']}
            next_index = dict.fromkeys(per_source, 0)
            cache, encountered_labels = {}, set()
            with TemporaryDirectory(prefix='.classification-', dir=destination) as temporary:
                stage = Path(temporary)
                with pq.ParquetFile(paths['title_records']) as source:
                    expected = manifest['total_source_rows']
                    if source.metadata.num_rows != expected or not set(TITLE_COLUMNS) <= set(source.schema_arrow.names):
                        raise PipelineError('Title-record schema or row count mismatch')
                    schema = pa.schema([source.schema_arrow.field(name) for name in TITLE_COLUMNS] +
                                       [pa.field('classification_status', pa.string()), pa.field('role_groups', pa.list_(pa.string())),
                                        pa.field('decision_source', pa.string()), pa.field('matched_rule_ids', pa.list_(pa.string())),
                                        pa.field('reason', pa.string())])
                    with pq.ParquetWriter(stage / 'title_classification.parquet', schema) as writer:
                        for batch in source.iter_batches(batch_size=16384, columns=TITLE_COLUMNS):
                            output = []
                            for record in batch.to_pylist():
                                sid, index, title = (record[key] for key in ('source_id', 'source_row_index', 'title_normalized'))
                                if sid not in next_index or index != next_index[sid]:
                                    raise PipelineError('Source row identity/order is not contiguous and unique')
                                next_index[sid] += 1
                                if title in labels:
                                    encountered_labels.add(title)
                                if title not in cache:
                                    cache[title] = decide_title(title, labels, candidates, rules)
                                decision = cache[title]
                                status, groups = decision['classification_status'], decision['role_groups']
                                if (status not in STATUSES or not isinstance(groups, list)
                                        or len(groups) != len(set(groups)) or any(g not in GROUPS for g in groups)
                                        or (status == 'KEEP' and not groups) or (status != 'KEEP' and groups)):
                                    raise PipelineError('Classification invariant violated')
                                statuses[status] += 1
                                per_source[sid][status] += 1
                                decisions[decision['decision_source']] += 1
                                roles.update(groups)
                                if len(groups) > 1:
                                    multi_group_keep_count += 1
                                output.append({**record, **decision})
                            writer.write_table(pa.Table.from_pylist(output, schema=schema))
                            progress(f'[4B.3] {sum(statuses.values()):,}/{expected:,} title records classified')
                if sum(statuses.values()) != expected or encountered_labels != set(labels):
                    raise PipelineError('Record count or human-title coverage mismatch')
                for sid, count in next_index.items():
                    if count != manifest['sources'][sid]['total_rows']:
                        raise PipelineError(f'Source count mismatch: {sid}')
                if any(file_sha256(path) != hashes[name] for name, path in paths.items()):
                    raise PipelineError('An input changed during classification')
                summary = {'status': 'completed', 'step': 'phase4b.3', 'recorded_at': recorded_at(),
                           'total_records': expected, 'status_counts': {s: statuses[s] for s in STATUSES},
                           'keep_role_counts': {g: roles[g] for g in GROUPS},
                           'multi_group_keep_count': multi_group_keep_count,
                           'decision_source_counts': {s: decisions[s] for s in DECISION_SOURCES},
                           'counts_by_source': {sid: {s: counts[s] for s in STATUSES} for sid, counts in per_source.items()},
                           'input_hashes': hashes, 'code_fingerprint': code_fingerprint()}
                atomic_text(stage / 'REPORT.md', classification_report(summary))
                names = ('title_classification.parquet', 'REPORT.md')
                summary['output_hashes'] = {name: file_sha256(stage / name) for name in names}
                for name in names:
                    os.replace(stage / name, destination / name)
                atomic_json(summary_path, summary)
        except BaseException as exc:
            atomic_json(summary_path, {'status': 'interrupted' if isinstance(exc, (KeyboardInterrupt, SystemExit)) else 'failed',
                                       'step': 'phase4b.3', 'recorded_at': recorded_at(), 'error': str(exc)})
            raise
    progress('[4B.3] completed')
    return summary

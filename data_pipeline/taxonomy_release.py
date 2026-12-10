"""Offline release build; never connects to MongoDB or changes human review."""
import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .errors import PipelineError
from .hashing import digest, file_sha256, code_fingerprint
from .reporting import atomic_json, atomic_text, recorded_at
from .taxonomy_release_validation import FIELDS, DEFAULT_VERSION, validate_concepts, validate_artifact, validate_version

ERROR_KEYS = ('pending', 'needs_fix', 'canonical_collision', 'alias_collision', 'invalid_merge',
              'invalid_group', 'tampered_row', 'missing_proposal', 'extra_proposal', 'duplicate_proposal',
              'invalid_decision', 'invalid_entity_type', 'invalid_canonical', 'invalid_reject_fields', 'invalid_review_schema')


@contextmanager
def release_lock(data: Path):
    data.mkdir(parents=True, exist_ok=True)
    lock = data / '.phase4f.lock'
    try:
        stream = lock.open('x', encoding='utf-8')
    except FileExistsError as exc:
        raise PipelineError('Phase 4F lock exists; verify no owner is running before manual removal') from exc
    try:
        with stream:
            stream.write(recorded_at())
        yield
    finally:
        lock.unlink(missing_ok=True)


def load_review(data: Path) -> tuple[list[dict], str]:
    root = data / 'taxonomy_review'
    summary = json.loads((root / 'summary.json').read_text(encoding='utf-8'))
    if summary.get('status') != 'completed' or summary.get('step') != 'phase4e':
        raise PipelineError('Phase 4E must be completed')
    if any(summary.get(k + '_count') != 0 for k in ERROR_KEYS):
        raise PipelineError('Phase 4E has unresolved or missing validation gates')
    source_hash = file_sha256(root / 'taxonomy_draft.parquet')
    if source_hash != summary.get('output_hashes', {}).get('taxonomy_draft.parquet'):
        raise PipelineError('Phase 4E source hash mismatch')
    if file_sha256(root / 'review_working.csv') != summary.get('review_working_hash'):
        raise PipelineError('Human review changed since Phase 4E build')
    available = pq.read_schema(root / 'taxonomy_draft.parquet').names
    rows = pq.read_table(root / 'taxonomy_draft.parquet', columns=[k for k in FIELDS if k in available]).to_pylist()
    rows = [{k: v for k, v in row.items() if not (k == 'relations' and v is None)} for row in rows]
    concepts = validate_concepts(rows)
    if len(concepts) != summary.get('taxonomy_concept_count') or sum(len(c['aliases']) for c in concepts) != summary.get('alias_count'):
        raise PipelineError('Phase 4E counts mismatch')
    return concepts, source_hash


def write_report(destination: Path, summary: dict) -> None:
    atomic_text(destination / 'REPORT.md', '# Phase 4F — Taxonomy release\n\n' + '\n'.join(
        f'- {k}: {summary.get(k)}' for k in ('version', 'status', 'source_hash', 'runtime_hash',
        'concept_count', 'alias_count', 'validation_error_count', 'mongo_import_count',
        'mongo_verified_count', 'published_at')) + '\n\nCounts by type: ' + str(summary.get('counts_by_type', {})) +
        '\n\nOffline artifacts remain VALIDATED. MongoDB publication is a separate verified operation.\n')
    summary['output_hashes']['REPORT.md'] = file_sha256(destination / 'REPORT.md')
    atomic_json(destination / 'summary.json', summary)


def build_release(data: Path, version: str = DEFAULT_VERSION, progress=print) -> dict:
    data = Path(data).resolve()
    validate_version(version)
    destination = data / 'taxonomy_runtime'
    with release_lock(data):
        progress('[4F] Verifying reviewed source and runtime constraints...')
        concepts, source_hash = load_review(data)
        artifact = dict(version=version, status='VALIDATED', concept_count=len(concepts),
                        alias_count=sum(len(c['aliases']) for c in concepts), source_hash=source_hash,
                        runtime_hash=digest(concepts), concepts=concepts)
        validate_artifact(artifact)
        destination.mkdir(parents=True, exist_ok=True)
        json_path = destination / f'taxonomy_v{version}.json'
        parquet_path = destination / f'taxonomy_v{version}.parquet'
        if json_path.exists():
            previous = json.loads(json_path.read_text(encoding='utf-8'))
            if previous != artifact:
                raise PipelineError('Version artifact is immutable; use a new version for changed contents')
        if parquet_path.exists() and validate_concepts([
                {k: v for k, v in row.items() if not (k == 'relations' and v is None)}
                for row in pq.read_table(parquet_path).to_pylist()]) != concepts:
            raise PipelineError('Existing version Parquet differs; refusing overwrite')
        atomic_json(json_path, artifact)
        schema = pa.schema([('concept_id', pa.string()), ('entity_type', pa.string()), ('canonical', pa.string()),
                            ('aliases', pa.list_(pa.string())), ('group', pa.string())])
        if any(row.get('relations') for row in concepts):
            schema = schema.append(pa.field('relations', pa.list_(pa.struct([
                ('type', pa.string()), ('target_concept_id', pa.string())]))))
        temporary = parquet_path.with_suffix('.parquet.tmp')
        try:
            pq.write_table(pa.Table.from_pylist(concepts, schema=schema), temporary)
            temporary.replace(parquet_path)
        finally:
            temporary.unlink(missing_ok=True)
        fingerprint = code_fingerprint()
        project = Path(__file__).resolve().parents[1]
        for folder in ('app/models', 'app/repositories', 'app/services'):
            for path in sorted((project / folder).glob('*taxonomy*.py')):
                fingerprint['files'][path.relative_to(project).as_posix()] = file_sha256(path)
        fingerprint['sha256'] = digest(fingerprint['files'])
        previous_summary = {}
        if (destination / 'summary.json').exists():
            previous_summary = json.loads((destination / 'summary.json').read_text(encoding='utf-8'))
        same_release = (previous_summary.get('version') == version
                        and previous_summary.get('runtime_hash') == artifact['runtime_hash'])
        summary = {k: v for k, v in artifact.items() if k != 'concepts'}
        summary.update(step='phase4f', recorded_at=recorded_at(), created_at=recorded_at(), validated_at=recorded_at(),
                       published_at=None, source_artifact='taxonomy_draft.parquet', validation_error_count=0,
                       counts_by_type=dict(sorted(Counter(c['entity_type'] for c in concepts).items())),
                       mongo_import_count=None, mongo_verified_count=None, code_fingerprint=fingerprint,
                       output_hashes={p.name: file_sha256(p) for p in (json_path, parquet_path)})
        if same_release:
            for key in ('created_at', 'validated_at', 'published_at', 'mongo_import_count', 'mongo_verified_count', 'status'):
                if key in previous_summary:
                    summary[key] = previous_summary[key]
        write_report(destination, summary)
        progress(f"[4F] VALIDATED: {len(concepts)} concepts, {artifact['alias_count']} aliases; {artifact['runtime_hash']}")
        return artifact

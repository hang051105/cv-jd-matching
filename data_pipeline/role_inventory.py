"""Phase 4B.1 offline title inventory; no acquisition or description fallback."""

import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import load_sources
from .errors import PipelineError
from .hashing import code_fingerprint, digest, file_sha256, stable_json
from .reporting import atomic_json, recorded_at
from .role_discovery import load_rules
from .role_inventory_reports import write_inventory_reports
from .role_title_readers import BATCH_SIZE, record_schema, title_batches
from .role_titles import TitleInventory, normalize_title

OUTPUTS = ("title_inventory.jsonl", "title_records.parquet", "candidate_titles.jsonl",
           "missing_title_records.jsonl", "candidate_titles_review.csv", "REPORT.md")
PROGRESS_ROWS = 100000


@contextmanager
def role_inventory_lock(data):
    data.mkdir(parents=True, exist_ok=True)
    lock = data / ".phase4b.lock"
    try:
        stream = lock.open("x", encoding="utf-8")
    except FileExistsError as exc:
        raise PipelineError(f"Phase 4B lock exists: {lock}; do not remove unless you confirm its owner has stopped") from exc
    try:
        with stream:
            stream.write(f"pid={os.getpid()} started={recorded_at()}\n")
        yield
    finally:
        lock.unlink(missing_ok=True)


def run_role_inventory(data, *, progress=lambda message: None):
    data = Path(data).resolve()
    destination = data / "role_filter"
    summary_path = destination / "summary.json"
    with role_inventory_lock(data):
        try:
            atomic_json(summary_path, {"status": "running", "step": "phase4b.1", "recorded_at": recorded_at()})
            source_config = data / "config/sources.json"
            rule_config = data / "config/role_title_discovery.json"
            sources = load_sources(source_config)
            version, rules = load_rules(rule_config)
            config_files = {"sources.json": file_sha256(source_config), "role_title_discovery.json": file_sha256(rule_config)}
            inventory = TitleInventory([s.id for s in sources])
            with TemporaryDirectory(prefix=".role-inventory-", dir=destination) as temporary:
                stage = Path(temporary)
                audits = _write_title_records(stage, data, sources, inventory, progress)
                statistics = write_inventory_reports(stage, inventory, rules, progress=progress)
                output_hashes = {name: file_sha256(stage / name) for name in OUTPUTS}
                for name in OUTPUTS:
                    os.replace(stage / name, destination / name)
                summary = {"status": "completed", "step": "phase4b.1", "recorded_at": recorded_at(),
                           "config_sha256": digest(config_files), "config_files": config_files,
                           "code_fingerprint": code_fingerprint(), "discovery_version": version,
                           "input_sources": audits, **statistics, "output_hashes": output_hashes,
                           "limitations": ["Candidate discovery only; no final role decisions.",
                                           "No description access, cleaning, deduplication, taxonomy or semantic processing.",
                                           "Unique raw/normalized title sets are held in RAM; full source documents are not.",
                                           "Seed rules are incomplete; NONE is not an outside-scope decision.",
                                           "Data artifacts are deterministic for identical inputs/code/dependencies; summary timestamp is run-specific.",
                                           "Raw cache is verified locally; no downloads. License notes remain user-supplied metadata."]}
                atomic_json(summary_path, summary)
        except BaseException as exc:
            status = "interrupted" if isinstance(exc, (KeyboardInterrupt, SystemExit)) else "failed"
            atomic_json(summary_path, {"status": status, "step": "phase4b.1", "recorded_at": recorded_at(),
                                       "error": f"{type(exc).__name__}: {exc}"})
            raise
    progress("Completed.")
    return summary


def _write_title_records(stage, data, sources, inventory, progress):
    import pyarrow as pa
    import pyarrow.parquet as pq

    schema = record_schema()
    pending, audits = [], []
    with pq.ParquetWriter(stage / "title_records.parquet", schema, compression="zstd") as writer, \
            (stage / "missing_title_records.jsonl").open("w", encoding="utf-8", newline="\n") as missing:
        for number, source in enumerate(sources, 1):
            progress(f"[4B.1][{number}/{len(sources)}] {source.id}")
            path = data / "raw" / source.id / f"dataset.{source.format}"
            if not path.is_file():
                raise PipelineError(f"{source.id}: raw cache missing: {path}; this command cannot download")
            before = path.stat()
            progress("  verifying local SHA-256...")
            actual = file_sha256(path, progress=lambda message: progress("  " + message))
            if actual != source.sha256:
                raise PipelineError(f"{source.id}: raw SHA-256 mismatch; expected {source.sha256}, actual {actual}")
            progress("  SHA-256 verified")
            scanned, next_progress = 0, PROGRESS_ROWS
            with title_batches(path, source) as (total, batches):
                progress(f"  reading {'id + ' if source.id_field and source.format == 'parquet' else ''}{source.title_field}...")
                for batch in batches:
                    for raw_row in batch.to_pylist():
                        raw = raw_row[source.title_field]
                        original_id = raw_row.get(source.id_field) if source.format == "parquet" and source.id_field else None
                        if original_id is not None and (isinstance(original_id, bool) or not isinstance(original_id, int)):
                            raise PipelineError(f"{source.id} row {scanned}: ID differs from inspected int64 schema")
                        record = {"source_id": source.id, "source_row_index": scanned, "source_record_id": original_id,
                                  "title_raw": raw, "title_normalized": normalize_title(raw)}
                        inventory.add(record)
                        if not record["title_normalized"]:
                            missing.write(stable_json({k: record[k] for k in ("source_id", "source_row_index", "source_record_id")}) + "\n")
                        pending.append(record)
                        if len(pending) == BATCH_SIZE:
                            writer.write_table(pa.Table.from_pylist(pending, schema=schema))
                            pending.clear()
                        scanned += 1
                        if scanned >= next_progress:
                            progress(f"  {scanned:,}" + (f"/{total:,}" if total is not None else " rows processed"))
                            next_progress += PROGRESS_ROWS
                if total is not None and scanned != total:
                    raise PipelineError(f"{source.id}: row count {scanned} differs from Parquet metadata {total}")
            after = path.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise PipelineError(f"{source.id}: raw file changed during inventory")
            audits.append({"id": source.id, "revision": source.revision, "file": path.relative_to(data).as_posix(),
                           "expected_sha256": source.sha256, "actual_sha256": actual, "rows": scanned,
                           "file_size": after.st_size, "license_note": source.license_note})
            progress(f"  {scanned:,}" + (f"/{total:,}" if total is not None else " rows processed") + "; done")
        if pending:
            writer.write_table(pa.Table.from_pylist(pending, schema=schema))
    return audits

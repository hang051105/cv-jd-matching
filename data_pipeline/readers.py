

import csv
import hashlib
import random

from .config import configured_columns
from .errors import PipelineError

BATCH_SIZE = 16384
SAMPLE_SIZE = 8
PROGRESS_ROWS = 100000
CSV_FIELD_LIMIT = 64 * 1024 * 1024


def _rng(source):
    # Seed once per source; never hash JD content or sort the corpus.
    seed = hashlib.sha256(f"{source.id}:{source.sha256}:inspection-v2".encode()).digest()
    return random.Random(int.from_bytes(seed, "big"))


def _validate(names, source):
    if len(names) != len(set(names)) or any(not name for name in names):
        raise PipelineError(f"{source.id}: duplicate/empty column names")
    missing = sorted(set(configured_columns(source)) - set(names))
    if missing:
        raise PipelineError(f"{source.id}: missing columns: {', '.join(missing)}")


def _sample(source, index, values):
    return {"source_id": source.id, "source_row_index": index,
            "source_record_id": values.get(source.id_field) if source.id_field else None,
            "title_raw": values[source.title_field], "raw_fields": values}


def _missing(columns):
    return {name: {"null_count": 0, "blank_count": 0} for name in columns}


def _finish(source, columns, rows, missing, samples, strategy):
    for counts in missing.values():
        counts["missing_count"] = counts["null_count"] + counts["blank_count"]
        counts["missing_ratio"] = counts["missing_count"] / rows if rows else None
    configured = set(configured_columns(source))
    return {"row_count": rows, "column_count": len(columns), "columns": columns,
            "configured_fields": {"title_field": source.title_field, "text_fields": source.text_fields,
                                  "id_field": source.id_field, "url_field": source.url_field},
            "unconfigured_columns_for_review": [column for column in columns if column["name"] not in configured],
            "missing": missing, "sample_strategy": strategy}, sorted(samples, key=lambda row: row["source_row_index"])


def inspect_csv(path, source, *, progress=lambda message: None):
    fields = configured_columns(source)
    missing, samples, rng = _missing(fields), [], _rng(source)
    previous_limit = csv.field_size_limit(CSV_FIELD_LIMIT)
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            names = next(reader, [])
            _validate(names, source)
            positions = {name: names.index(name) for name in fields}
            columns = [{"name": name, "type": "CSV text (no native typed schema)"} for name in names]
            progress("schema loaded; scanning configured fields...")
            rows = 0
            for values in reader:
                if not values:
                    continue
                if len(values) != len(names):
                    raise PipelineError(f"{source.id}: malformed CSV data row {rows}: column count mismatch")
                for name, position in positions.items():
                    value = values[position]
                    if not value or value.isspace():
                        missing[name]["blank_count"] += 1
                # Reservoir Algorithm R: O(1) extra work/row; eight raw samples max.
                slot = rows if rows < SAMPLE_SIZE else rng.randrange(rows + 1)
                if slot < SAMPLE_SIZE:
                    sample = _sample(source, rows, {name: values[position] for name, position in positions.items()})
                    if rows < SAMPLE_SIZE:
                        samples.append(sample)
                    else:
                        samples[slot] = sample
                rows += 1
                if rows % PROGRESS_ROWS == 0:
                    progress(f"{rows:,} rows inspected")
        progress(f"{rows:,} rows inspected; done")
        return _finish(source, columns, rows, missing, samples, "seeded reservoir R; raw file hash + source ID; up to 8 rows")
    finally:
        csv.field_size_limit(previous_limit)


def inspect_parquet(path, source, *, progress=lambda message: None):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    fields = configured_columns(source)
    missing, samples = _missing(fields), []
    with pq.ParquetFile(path) as parquet:
        schema = parquet.schema_arrow
        _validate(schema.names, source)
        total = parquet.metadata.num_rows
        columns = [{"name": field.name, "type": str(field.type)} for field in schema]
        progress(f"parquet metadata loaded: {total:,} rows; {len(columns)} columns")
        selected = sorted(_rng(source).sample(range(total), min(SAMPLE_SIZE, total)))
        selected_cursor, scanned, next_progress = 0, 0, PROGRESS_ROWS
        progress(f"scanning {len(fields)} configured fields in batches...")
        for batch in parquet.iter_batches(batch_size=BATCH_SIZE, columns=fields):
            for name in fields:
                array = batch.column(batch.schema.get_field_index(name))
                if pa.types.is_dictionary(array.type):
                    array = array.dictionary_decode()
                missing[name]["null_count"] += pc.sum(pc.cast(pc.is_null(array, nan_is_null=True), pa.int64())).as_py() or 0
                if pa.types.is_string(array.type) or pa.types.is_large_string(array.type):
                    blank = pc.equal(pc.utf8_length(pc.utf8_trim_whitespace(array)), 0)
                    missing[name]["blank_count"] += pc.sum(pc.cast(blank, pa.int64())).as_py() or 0
            end = scanned + batch.num_rows
            while selected_cursor < len(selected) and selected[selected_cursor] < end:
                index = selected[selected_cursor]
                values = batch.slice(index - scanned, 1).to_pylist()[0]
                samples.append(_sample(source, index, values))
                selected_cursor += 1
            scanned = end
            if scanned >= next_progress:
                progress(f"{scanned:,}/{total:,} rows inspected")
                next_progress = (scanned // PROGRESS_ROWS + 1) * PROGRESS_ROWS
        if scanned != total:
            raise PipelineError(f"{source.id}: scanned rows {scanned} differ from metadata {total}")
    progress(f"{total:,} rows inspected; done")
    return _finish(source, columns, total, missing, samples, "seeded uniform indices from metadata row count; up to 8 raw rows")


def inspect_source(path, source, *, progress=lambda message: None):
    try:
        reader = inspect_csv if source.format == "csv" else inspect_parquet
        return reader(path, source, progress=progress)
    except PipelineError:
        raise
    except Exception as exc:
        raise PipelineError(f"{source.id}: inspection failed for {path}: {exc}") from exc

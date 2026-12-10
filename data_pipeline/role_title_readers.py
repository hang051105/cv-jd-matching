"""Projected title batches only; no Phase 4A configured-text reader reuse."""

from contextlib import contextmanager

from .errors import PipelineError

BATCH_SIZE = 16384
CSV_BLOCK_SIZE = 16 * 1024 * 1024


def title_columns(source):
    return [source.id_field, source.title_field] if source.format == "parquet" and source.id_field else [source.title_field]


@contextmanager
def title_batches(path, source):
    import pyarrow as pa
    import pyarrow.csv as csv
    import pyarrow.parquet as pq

    fields = title_columns(source)
    try:
        if source.format == "parquet":
            with pq.ParquetFile(path) as parquet:
                missing = sorted(set(fields) - set(parquet.schema_arrow.names))
                if missing:
                    raise PipelineError(f"{source.id}: missing title columns: {', '.join(missing)}")
                yield parquet.metadata.num_rows, parquet.iter_batches(batch_size=BATCH_SIZE, columns=fields)
        else:
            # CSV bytes must be parsed to locate quoted fields, but only the title
            # column is materialized. Annotation/text fields never leave the reader.
            with csv.open_csv(path, read_options=csv.ReadOptions(block_size=CSV_BLOCK_SIZE, encoding="utf8"),
                              parse_options=csv.ParseOptions(newlines_in_values=True),
                              convert_options=csv.ConvertOptions(include_columns=fields,
                                                                 column_types={source.title_field: pa.string()},
                                                                 strings_can_be_null=False)) as reader:
                yield None, iter(reader)
    except PipelineError:
        raise
    except Exception as exc:
        raise PipelineError(f"{source.id}: title-only read failed: {exc}") from exc


def record_schema():
    import pyarrow as pa

    # Tinix id is int64 in the user-confirmed Phase 4A schema. CSV IDs are null.
    return pa.schema([("source_id", pa.string()), ("source_row_index", pa.int64()),
                      ("source_record_id", pa.int64()), ("title_raw", pa.string()), ("title_normalized", pa.string())])

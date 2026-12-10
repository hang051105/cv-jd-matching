"""Fetch requested source rows only; projected, bounded source decoding."""

import csv
import sys

from .errors import PipelineError


def source_fields(source):
    return [source.title_field, *source.text_fields, *([source.id_field] if source.id_field else [])]


def selected_source_rows(path, source, indices, progress=lambda message: None):
    fields = source_fields(source)
    if not indices:
        return
    max_index = max(indices)
    if source.format == 'csv':
        # CSV has no row index: quoting must be traversed, but unselected field
        # values are never accessed/exported or sent to resolution.
        previous = csv.field_size_limit()
        limit = sys.maxsize
        while True:
            try:
                csv.field_size_limit(limit)
                break
            except OverflowError:
                limit //= 10
        try:
            with path.open(encoding='utf-8-sig', newline='') as stream:
                reader = csv.reader(stream)
                header = next(reader, [])
                if len(set(header)) != len(header) or not set(fields) <= set(header):
                    raise PipelineError(f'{source.id}: missing/duplicate source columns')
                positions = {field: header.index(field) for field in fields}
                index = -1
                for values in reader:
                    # Match the inventory CSV reader's default empty-line policy.
                    if not values:
                        continue
                    index += 1
                    if index in indices:
                        yield index, {field: values[pos] if pos < len(values) else None for field, pos in positions.items()}
                    if (index + 1) % 10000 == 0:
                        progress(f'[4B.4] {source.id}: {index + 1:,} CSV rows traversed')
                    if index >= max_index:
                        break
        finally:
            csv.field_size_limit(previous)
    else:
        import pyarrow as pa
        import pyarrow.parquet as pq

        requested = sorted(indices)
        cursor, offset = 0, 0
        with pq.ParquetFile(path) as parquet:
            if not set(fields) <= set(parquet.schema_arrow.names):
                raise PipelineError(f'{source.id}: missing source columns')
            for group in range(parquet.num_row_groups):
                end = offset + parquet.metadata.row_group(group).num_rows
                if cursor == len(requested):
                    break
                if requested[cursor] >= end:
                    offset = end
                    continue
                for batch in parquet.iter_batches(batch_size=2048, row_groups=[group], columns=fields):
                    stop = offset + batch.num_rows
                    selected = []
                    while cursor < len(requested) and requested[cursor] < stop:
                        selected.append(requested[cursor] - offset)
                        cursor += 1
                    if selected:
                        rows = batch.take(pa.array(selected, type=pa.int64())).to_pylist()
                        for index, row in zip(selected, rows):
                            yield offset + index, row
                    offset = stop
                progress(f'[4B.4] {source.id}: {cursor:,}/{len(requested):,} requested rows fetched')

import csv

import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.role_title_readers import title_batches


@pytest.mark.parametrize("source_index", [0, 1])
def test_csv_projects_title_only_and_keeps_raw(tmp_path, frozen_sources, source_index, monkeypatch):
    import pyarrow.csv as arrow_csv

    source = frozen_sources[source_index]
    path = tmp_path / "source.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([source.title_field, "description", "it_role_type"])
        writer.writerow(["  .NET\r\nDeveloper  ", "Backend " * 1000, "FRONTEND"])
        writer.writerow(["", "ignore", "ignore"])
    native = arrow_csv.open_csv
    projected = []
    def instrument(*args, **kwargs):
        projected.append(kwargs["convert_options"].include_columns)
        return native(*args, **kwargs)
    monkeypatch.setattr(arrow_csv, "open_csv", instrument)
    with title_batches(path, source) as (total, batches):
        assert total is None
        rows = [row for batch in batches for row in batch.to_pylist()]
    assert projected == [[source.title_field]]
    assert rows == [{source.title_field: "  .NET\r\nDeveloper  "}, {source.title_field: ""}]


def test_tinix_reads_exactly_id_and_title(tmp_path, frozen_sources, monkeypatch):
    import pyarrow as pa
    import pyarrow.parquet as pq

    source = frozen_sources[2]
    path = tmp_path / "source.parquet"
    pq.write_table(pa.table({"id": [1, 2], "job_title": [None, "Backend"], "job_description": ["x", "x"],
                            "requirements": ["x", "x"], "job_industry": ["x", "x"]}), path)
    native = pq.ParquetFile.iter_batches
    projected = []
    def instrument(self, *args, **kwargs):
        projected.append(kwargs["columns"])
        yield from native(self, *args, **kwargs)
    monkeypatch.setattr(pq.ParquetFile, "iter_batches", instrument)
    with title_batches(path, source) as (total, batches):
        assert total == 2
        rows = [row for batch in batches for row in batch.to_pylist()]
    assert projected == [["id", "job_title"]]
    assert rows == [{"id": 1, "job_title": None}, {"id": 2, "job_title": "Backend"}]


def test_missing_title_column_fails_without_fallback(tmp_path, frozen_sources):
    path = tmp_path / "source.csv"
    path.write_text("description\nBackend Developer\n", encoding="utf-8")
    with pytest.raises(PipelineError, match="title-only read failed"):
        with title_batches(path, frozen_sources[0]) as (_, batches):
            list(batches)

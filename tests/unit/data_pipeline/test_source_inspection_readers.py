import csv

import pytest

from data_pipeline.config import configured_columns
from data_pipeline.errors import PipelineError
from data_pipeline.readers import inspect_source


def test_csv_stream_count_missingness_raw_samples_and_full_schema(tmp_path, frozen_sources, monkeypatch):
    import data_pipeline.readers as readers

    monkeypatch.setattr(readers, "PROGRESS_ROWS", 2)
    source = frozen_sources[0]
    path = tmp_path / "input.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["job_title", "description", "requirements_text", "industry", "llm_annotation"])
        writer.writerows([["Title", "<p>C++\r\nC#</p>", "", "raw", "not approved"],
                          ["  ", "\t", "C#", "", "not approved"],
                          ["NA", "x" * 200000, "null", "", "not approved"]])
    messages = []
    profile, samples = inspect_source(path, source, progress=messages.append)
    assert profile["row_count"] == 3 and profile["column_count"] == 5
    assert set(profile["missing"]) == set(configured_columns(source))
    assert profile["missing"]["job_title"] == {"null_count": 0, "blank_count": 1, "missing_count": 1, "missing_ratio": 1 / 3}
    assert profile["missing"]["description"]["blank_count"] == 1
    assert profile["missing"]["requirements_text"]["blank_count"] == 1
    assert samples[0]["raw_fields"]["description"] == "<p>C++\r\nC#</p>"
    assert "llm_annotation" not in samples[0]["raw_fields"]
    assert {c["name"] for c in profile["unconfigured_columns_for_review"]} == {"industry", "llm_annotation"}
    assert "2 rows inspected" in messages


@pytest.mark.parametrize("header,row,message", [
    ("job_title,description", "a,b", "missing columns: requirements_text"),
    ("job_title,description,requirements_text", "a,b,c,extra", "column count mismatch"),
    ("job_title,description,requirements_text,description", "a,b,c,d", "duplicate/empty")])
def test_csv_schema_and_shape_errors_are_explicit(tmp_path, frozen_sources, header, row, message):
    path = tmp_path / "bad.csv"
    path.write_text(header + "\n" + row + "\n", encoding="utf-8")
    with pytest.raises(PipelineError, match=message):
        inspect_source(path, frozen_sources[0])


def test_csv_header_only_has_zero_rows(tmp_path, frozen_sources):
    path = tmp_path / "empty.csv"
    path.write_text("job_title,description,requirements_text\n", encoding="utf-8")
    profile, samples = inspect_source(path, frozen_sources[0])
    assert profile["row_count"] == 0 and samples == []
    assert profile["missing"]["job_title"]["missing_ratio"] is None


def test_parquet_metadata_projection_missing_counts_and_progress(tmp_path, frozen_sources, monkeypatch):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import data_pipeline.readers as readers

    source = frozen_sources[2]
    path = tmp_path / "input.parquet"
    rows = [{"id": index, "job_title": title, "job_description": "<p>raw</p>", "requirements": req,
             "unused_big_column": "not consumed", "industry": "metadata only"}
            for index, (title, req) in enumerate([(None, ""), (" ", None), ("Role", "C++")])]
    pq.write_table(pa.Table.from_pylist(rows), path, row_group_size=1)
    native = pq.ParquetFile.iter_batches
    requested = []
    def batches(self, *args, **kwargs):
        requested.append(kwargs["columns"])
        assert kwargs["columns"] == configured_columns(source)
        yield from native(self, *args, **kwargs)
    monkeypatch.setattr(pq.ParquetFile, "iter_batches", batches)
    monkeypatch.setattr(readers, "BATCH_SIZE", 2)
    monkeypatch.setattr(readers, "PROGRESS_ROWS", 2)
    messages = []
    profile, samples = inspect_source(path, source, progress=messages.append)
    assert requested and profile["row_count"] == 3
    assert profile["column_count"] == 6
    assert {c["name"]: c["type"] for c in profile["columns"]}["id"] == "int64"
    assert profile["missing"]["job_title"] == {"null_count": 1, "blank_count": 1, "missing_count": 2, "missing_ratio": 2 / 3}
    assert profile["missing"]["requirements"]["missing_count"] == 2
    assert "unused_big_column" not in samples[0]["raw_fields"]
    assert samples[0]["source_record_id"] == 0
    assert any("metadata loaded: 3 rows" in message for message in messages)
    assert any("2/3 rows inspected" in message for message in messages)


def test_parquet_required_columns_checked_before_scan(tmp_path, frozen_sources, monkeypatch):
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = tmp_path / "bad.parquet"
    pq.write_table(pa.table({"id": [1], "job_title": ["Job"]}), path)
    monkeypatch.setattr(pq.ParquetFile, "iter_batches", lambda *a, **k: pytest.fail("must validate first"))
    with pytest.raises(PipelineError, match="tinix: missing columns: job_description, requirements"):
        inspect_source(path, frozen_sources[2])


def test_samples_deterministic_bounded_and_not_first_rows(inspection_corpus, monkeypatch):
    import data_pipeline.readers as readers

    data, sources = inspection_corpus
    for source in sources:
        path = data / "raw" / source.id / f"dataset.{source.format}"
        first = inspect_source(path, source)[1]
        monkeypatch.setattr(readers, "BATCH_SIZE", 3)
        second = inspect_source(path, source)[1]
        assert first == second and len(first) == 8
        assert [sample["source_row_index"] for sample in first] != list(range(8))
        for sample in first:
            assert sample["title_raw"] == f"Title {sample['source_row_index']}"

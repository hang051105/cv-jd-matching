import csv
import json
import shutil
from pathlib import Path

import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.hashing import file_sha256
from data_pipeline.role_inventory import OUTPUTS, run_role_inventory

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def role_corpus(tmp_path, monkeypatch, frozen_sources):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import data_pipeline.role_inventory as module

    data = tmp_path / "data"
    (data / "config").mkdir(parents=True)
    for name in ("sources.json", "role_title_discovery.json"):
        shutil.copyfile(ROOT / "data/config" / name, data / "config" / name)
    synthetic = []
    titles = {"vietjobs": ["Backend Developer", "FRONTEND Developer", "Java Developer"],
              "it_job_posting": ["BACKEND DEVELOPER", "Business / Data Analyst", "UI/UX Designer"],
              "tinix": ["Backend Developer", None, " \t", "QC Engineer", "Full Stack Developer"]}
    for source in frozen_sources:
        folder = data / "raw" / source.id
        folder.mkdir(parents=True)
        path = folder / f"dataset.{source.format}"
        if source.format == "csv":
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow([source.title_field, "description", "it_role_type"])
                for title in titles[source.id]:
                    writer.writerow([title, "ignored Backend Developer", "ignored annotation"])
        else:
            pq.write_table(pa.table({"id": list(range(100, 105)), "job_title": titles[source.id],
                                    "job_description": ["ignored Frontend Developer"] * 5,
                                    "requirements": ["ignored"] * 5}), path)
        synthetic.append(source.model_copy(update={"sha256": file_sha256(path)}))
    monkeypatch.setattr(module, "load_sources", lambda path: synthetic)
    # Sentinels must never be modified/locked by Phase 4B.1.
    (data / "inspection").mkdir()
    (data / "inspection/summary.json").write_text('{"status":"completed","step":"phase4a"}', encoding="utf-8")
    (data / ".phase4a.lock").write_text("unrelated", encoding="utf-8")
    return data, synthetic


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_inventory_traceability_missingness_and_reports(role_corpus, monkeypatch):
    import pyarrow.parquet as pq
    import data_pipeline.role_inventory as module

    data, sources = role_corpus
    monkeypatch.setattr(module, "PROGRESS_ROWS", 2)
    original_inspection = (data / "inspection/summary.json").read_bytes()
    messages = []
    result = run_role_inventory(data, progress=messages.append)
    assert result["status"] == "completed" and result["step"] == "phase4b.1"
    assert result["total_source_rows"] == 11
    assert result["rows_with_title"] == 9 and result["missing_title_rows"] == 2
    assert result["sources"]["tinix"]["missing_title_rows"] == 2
    output = data / "role_filter"
    records = pq.read_table(output / "title_records.parquet").to_pylist()
    assert len(records) == 11
    assert set(records[0]) == {"source_id", "source_row_index", "source_record_id", "title_raw", "title_normalized"}
    assert records[1]["title_raw"] == "FRONTEND Developer"
    assert all(r["source_record_id"] is None for r in records if r["source_id"] != "tinix")
    missing = read_jsonl(output / "missing_title_records.jsonl")
    assert missing == [{"source_id": "tinix", "source_row_index": 1, "source_record_id": 101},
                       {"source_id": "tinix", "source_row_index": 2, "source_record_id": 102}]
    inventory = read_jsonl(output / "title_inventory.jsonl")
    assert inventory[0]["title_normalized"] == "backend developer"
    assert inventory[0]["total_count"] == 3
    assert inventory[0]["source_counts"] == {"vietjobs": 1, "it_job_posting": 1, "tinix": 1}
    assert inventory == sorted(inventory, key=lambda row: (-row["total_count"], row["title_normalized"]))
    candidates = read_jsonl(output / "candidate_titles.jsonl")
    assert all(row["candidate_signals"] and row["candidate_status"] != "NONE" for row in candidates)
    assert result["candidate_status_counts"]["NONE"]["titles"] == 1
    assert sum(v["titles"] for v in result["candidate_status_counts"].values()) == len(inventory)
    report = (output / "REPORT.md").read_text(encoding="utf-8")
    for heading in ("Top normalized titles", "Top ambiguous titles", "Multi-group conflicts", "Cross-source", "Missing-title"):
        assert heading.casefold() in report.casefold()
    for source in sources:
        assert file_sha256(data / "raw" / source.id / f"dataset.{source.format}") == source.sha256
    assert messages[0] == "[4B.1][1/3] vietjobs" and messages[-1] == "Completed."
    assert any("2/5" in message for message in messages)
    assert not (data / ".phase4b.lock").exists()
    assert (data / ".phase4a.lock").read_text() == "unrelated"
    assert (data / "inspection/summary.json").read_bytes() == original_inspection


def test_data_outputs_are_byte_deterministic(role_corpus):
    data, _ = role_corpus
    first = run_role_inventory(data)
    snapshots = {name: (data / "role_filter" / name).read_bytes() for name in OUTPUTS}
    second = run_role_inventory(data)
    assert first["output_hashes"] == second["output_hashes"]
    for name, raw in snapshots.items():
        assert (data / "role_filter" / name).read_bytes() == raw
    assert first["candidate_status_counts"] == second["candidate_status_counts"]


def test_completed_is_published_only_after_all_outputs(role_corpus, monkeypatch):
    import data_pipeline.role_inventory as module

    data, _ = role_corpus
    original = module.atomic_json
    statuses = []
    def observe(path, value):
        statuses.append(value["status"])
        if value["status"] == "completed":
            for name in OUTPUTS:
                assert file_sha256(data / "role_filter" / name) == value["output_hashes"][name]
        original(path, value)
    monkeypatch.setattr(module, "atomic_json", observe)
    run_role_inventory(data)
    assert statuses == ["running", "completed"]


@pytest.mark.parametrize("error,status", [(PipelineError("read failure"), "failed"), (KeyboardInterrupt(), "interrupted")])
def test_failure_interrupt_release_lock_and_invalidate_success(role_corpus, monkeypatch, error, status):
    import data_pipeline.role_inventory as module

    data, _ = role_corpus
    run_role_inventory(data)
    def fail(*args):
        assert json.loads((data / "role_filter/summary.json").read_text())["status"] == "running"
        raise error
    monkeypatch.setattr(module, "_write_title_records", fail)
    with pytest.raises(type(error)):
        run_role_inventory(data)
    assert json.loads((data / "role_filter/summary.json").read_text())["status"] == status
    assert not (data / ".phase4b.lock").exists()
    assert not list((data / "role_filter").glob(".role-inventory-*"))


def test_other_process_lock_is_not_removed(role_corpus):
    data, _ = role_corpus
    lock = data / ".phase4b.lock"
    lock.write_text("other process", encoding="utf-8")
    with pytest.raises(PipelineError, match="lock exists"):
        run_role_inventory(data)
    assert lock.read_text() == "other process"


@pytest.mark.parametrize("mode", ["missing", "bad_hash"])
def test_local_cache_required_without_download(role_corpus, mode):
    data, sources = role_corpus
    source = sources[0]
    path = data / "raw" / source.id / f"dataset.{source.format}"
    if mode == "missing":
        path.unlink()  # Synthetic pytest fixture only.
    else:
        path.write_bytes(b"invalid cache")
    with pytest.raises(PipelineError, match="cache missing|SHA-256 mismatch"):
        run_role_inventory(data)
    assert json.loads((data / "role_filter/summary.json").read_text())["status"] == "failed"
    assert not (data / ".phase4b.lock").exists()


def test_failed_publish_does_not_publish_completed(role_corpus, monkeypatch):
    import data_pipeline.role_inventory as module

    data, _ = role_corpus
    original = module.os.replace
    def fail(source, destination):
        if Path(destination).name == "candidate_titles.jsonl":
            raise OSError("simulated publish failure")
        return original(source, destination)
    monkeypatch.setattr(module.os, "replace", fail)
    with pytest.raises(OSError, match="publish failure"):
        run_role_inventory(data)
    assert json.loads((data / "role_filter/summary.json").read_text())["status"] == "failed"
    assert not (data / ".phase4b.lock").exists()

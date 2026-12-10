import json

import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.hashing import file_sha256
from data_pipeline.inspection import run_inspection


def test_running_then_completed_only_after_three_outputs(inspection_corpus, monkeypatch):
    import data_pipeline.inspection as inspection

    data, sources = inspection_corpus
    original_write = inspection.atomic_json
    statuses, messages = [], []
    raw_hashes = {s.id: file_sha256(data / "raw" / s.id / f"dataset.{s.format}") for s in sources}
    def observe(path, value):
        if path.name == "summary.json":
            statuses.append(value["status"])
            if value["status"] == "completed":
                assert (data / "inspection/REPORT.md").is_file()
                assert (data / "inspection/samples.json").is_file()
                for name, checksum in value["output_hashes"].items():
                    assert file_sha256(data / "inspection" / name) == checksum
        original_write(path, value)
    monkeypatch.setattr(inspection, "atomic_json", observe)
    result = run_inspection(data, offline=True, progress=messages.append)
    assert statuses == ["running", "completed"]
    assert result["step"] == "phase4a"
    assert [s["row_count"] for s in result["sources"]] == [30, 30, 30]
    assert result["config_sha256"] == file_sha256(data / "config/sources.json")
    assert messages[0] == "[1/3] vietjobs" and messages[-1] == "Completed."
    assert not (data / ".phase4a.lock").exists()
    assert sorted(p.name for p in (data / "inspection").iterdir()) == ["REPORT.md", "samples.json", "summary.json"]
    assert not (data / "processed").exists() and not (data / "reports").exists()
    for source in sources:
        assert file_sha256(data / "raw" / source.id / f"dataset.{source.format}") == raw_hashes[source.id]


@pytest.mark.parametrize("error,status", [(PipelineError("schema failure"), "failed"), (KeyboardInterrupt(), "interrupted")])
def test_failure_and_interrupt_invalidate_previous_success_and_release_lock(inspection_corpus, monkeypatch, error, status):
    import data_pipeline.inspection as inspection

    data, _ = inspection_corpus
    run_inspection(data, offline=True)
    def fail(*args, **kwargs):
        current = json.loads((data / "inspection/summary.json").read_text())
        assert current["status"] == "running"
        raise error
    monkeypatch.setattr(inspection, "inspect_source", fail)
    with pytest.raises(type(error)):
        run_inspection(data, offline=True)
    summary = json.loads((data / "inspection/summary.json").read_text())
    assert summary["status"] == status
    assert not (data / ".phase4a.lock").exists()


def test_existing_lock_is_not_removed_or_overwritten(inspection_corpus):
    data, _ = inspection_corpus
    lock = data / ".phase4a.lock"
    lock.write_text("other run", encoding="utf-8")
    with pytest.raises(PipelineError, match="Lock exists"):
        run_inspection(data, offline=True)
    assert lock.read_text() == "other run"


def test_failed_report_write_cannot_publish_completed(inspection_corpus, monkeypatch):
    import data_pipeline.inspection as inspection

    data, _ = inspection_corpus
    def fail(*args):
        raise OSError("simulated report failure")
    monkeypatch.setattr(inspection, "atomic_text", fail)
    with pytest.raises(OSError, match="report failure"):
        run_inspection(data, offline=True)
    assert json.loads((data / "inspection/summary.json").read_text())["status"] == "failed"
    assert not (data / ".phase4a.lock").exists()


def test_cli_only_inspect_and_flushed_progress(monkeypatch, capsys, tmp_path):
    import data_pipeline.__main__ as cli

    def fake_run(data, *, offline, progress):
        assert data == tmp_path and offline
        progress("[1/3] vietjobs")
        progress("Completed.")
    monkeypatch.setattr(cli, "run_inspection", fake_run)
    cli.main(["inspect", "--offline", "--data-dir", str(tmp_path)])
    assert "[1/3] vietjobs" in capsys.readouterr().out
    for command in ("prepare", "mine", "review"):
        with pytest.raises(SystemExit) as error:
            cli.main([command])
        assert error.value.code == 2


def test_atomic_summary_replace_failure_keeps_running_marker(tmp_path, monkeypatch):
    import data_pipeline.reporting as reporting

    path = tmp_path / "summary.json"
    reporting.atomic_json(path, {"status": "running"})
    def fail(*args):
        raise OSError("replace failure")
    monkeypatch.setattr(reporting.os, "replace", fail)
    with pytest.raises(OSError):
        reporting.atomic_json(path, {"status": "completed"})
    assert json.loads(path.read_text())["status"] == "running"
    assert not path.with_name("summary.json.tmp").exists()

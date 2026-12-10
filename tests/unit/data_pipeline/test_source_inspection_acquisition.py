from hashlib import sha256
from io import BytesIO

import pytest

from data_pipeline.acquisition import acquire
from data_pipeline.errors import PipelineError
from data_pipeline.hashing import file_sha256


def test_valid_cache_reused_and_progress_reported(tmp_path, frozen_sources):
    source = frozen_sources[0].model_copy(update={"sha256": sha256(b"abc").hexdigest()})
    path = tmp_path / source.id / "dataset.csv"
    path.parent.mkdir()
    path.write_bytes(b"abc")
    messages = []
    result, actual = acquire(source, tmp_path, offline=True, progress=messages.append,
                             opener=lambda *a, **k: pytest.fail("must not download"))
    assert result == path and actual == file_sha256(path)
    assert actual == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert any("cache found" in m for m in messages)
    assert any("SHA-256 verified" in m for m in messages)


def test_bad_cache_rejected_without_overwrite(tmp_path, frozen_sources):
    source = frozen_sources[0]
    path = tmp_path / source.id / "dataset.csv"
    path.parent.mkdir()
    path.write_bytes(b"suspect")
    with pytest.raises(PipelineError, match="cached SHA-256 mismatch"):
        acquire(source, tmp_path, opener=lambda *a, **k: pytest.fail("no download"))
    assert path.read_bytes() == b"suspect"


def test_offline_missing_file(tmp_path, frozen_sources):
    with pytest.raises(PipelineError, match="offline"):
        acquire(frozen_sources[0], tmp_path, offline=True)


def test_download_uses_partial_and_verifies_before_publish(tmp_path, frozen_sources):
    source = frozen_sources[0].model_copy(update={"sha256": sha256(b"payload").hexdigest()})
    target = tmp_path / source.id / "dataset.csv"
    def opener(request, timeout):
        assert request.full_url == source.url and timeout == 60
        assert not target.exists()
        assert target.with_suffix(".csv.part").exists()
        return BytesIO(b"payload")
    path, actual = acquire(source, tmp_path, opener=opener)
    assert path.read_bytes() == b"payload" and actual == source.sha256
    assert not target.with_suffix(".csv.part").exists()


@pytest.mark.parametrize("failure", ["hash", "network", "interrupt"])
def test_failed_download_cleans_only_its_partial(tmp_path, frozen_sources, failure):
    def opener(*args, **kwargs):
        if failure == "network":
            raise OSError("connection failed")
        if failure == "interrupt":
            raise KeyboardInterrupt
        return BytesIO(b"wrong hash")
    exception = KeyboardInterrupt if failure == "interrupt" else PipelineError
    with pytest.raises(exception):
        acquire(frozen_sources[0], tmp_path, opener=opener)
    assert list((tmp_path / frozen_sources[0].id).iterdir()) == []


def test_existing_partial_is_retained(tmp_path, frozen_sources):
    path = tmp_path / frozen_sources[0].id / "dataset.csv.part"
    path.parent.mkdir()
    path.write_bytes(b"old partial")
    with pytest.raises(PipelineError, match="pre-existing partial"):
        acquire(frozen_sources[0], tmp_path)
    assert path.read_bytes() == b"old partial"

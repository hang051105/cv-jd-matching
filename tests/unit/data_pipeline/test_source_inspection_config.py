import json
from pathlib import Path

import pytest

from data_pipeline.config import configured_columns, load_sources
from data_pipeline.errors import PipelineError

CONFIG = Path(__file__).resolve().parents[3] / "data/config/sources.json"


def test_exact_frozen_sources_and_configured_columns(frozen_sources):
    assert [source.id for source in frozen_sources] == ["vietjobs", "it_job_posting", "tinix"]
    assert [(s.revision, s.sha256) for s in frozen_sources] == [
        ("ea140511b77935704e93d21c2973b72f46d48902", "85862b06fda4e814fe0c1d8622f173d189c92758345f77df16d1232d0c49d477"),
        ("6af3d7cb7fbd05dcff7962fd40f85a20129fc9ac", "68c70420d9a12381a5731f0dbee1cc2b4d2123a94882eb95bd0104a1201e8b69"),
        ("679c3a17347ff6ce769d9bf510c122a087493cf6", "4d5e11b58490edc40900386986de71e844cd9f0f3a5fc714418747f66462f834")]
    assert configured_columns(frozen_sources[0]) == ["job_title", "description", "requirements_text"]
    assert configured_columns(frozen_sources[1]) == ["title", "description", "job_url"]
    assert configured_columns(frozen_sources[2]) == ["job_title", "job_description", "requirements", "id"]


@pytest.mark.parametrize("field,value", [("revision", "bad"), ("revision", "0" * 40),
                                      ("sha256", "bad"), ("sha256", "0" * 64),
                                      ("url", "https://example.invalid/changed"), ("title_field", "guess")])
def test_changed_source_contract_is_rejected(tmp_path, field, value):
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    data[0][field] = value
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(PipelineError):
        load_sources(path)


@pytest.mark.parametrize("mode", ["missing", "extra", "duplicate"])
def test_exactly_three_unique_sources_required(tmp_path, mode):
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    if mode == "missing":
        data.pop()
    elif mode == "extra":
        data.append(dict(data[0], id="fourth"))
    else:
        data[1] = data[0]
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(PipelineError):
        load_sources(path)

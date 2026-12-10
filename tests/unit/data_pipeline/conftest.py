import csv
import hashlib
import shutil
from pathlib import Path

import pytest

from data_pipeline.config import load_sources

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def frozen_sources():
    return load_sources(ROOT / "data/config/sources.json")


@pytest.fixture
def inspection_corpus(tmp_path, monkeypatch, frozen_sources):
    """Synthetic fixtures only; created when the user runs pytest."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    import data_pipeline.inspection as inspection

    data = tmp_path / "data"
    (data / "config").mkdir(parents=True)
    shutil.copyfile(ROOT / "data/config/sources.json", data / "config/sources.json")
    synthetic = []
    for source in frozen_sources:
        folder = data / "raw" / source.id
        folder.mkdir(parents=True)
        rows = []
        for index in range(30):
            row = {source.title_field: f"Title {index}", **{name: f"<p>C++ C# .NET Node.js CI/CD {index}</p>" for name in source.text_fields},
                   "annotation_not_approved": "not an input", "industry": "unmapped raw metadata"}
            if source.id_field:
                row[source.id_field] = f"original-{index}"
            if source.url_field:
                row[source.url_field] = f"https://example.invalid/{index}"
            rows.append(row)
        path = folder / f"dataset.{source.format}"
        if source.format == "csv":
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
        else:
            pq.write_table(pa.Table.from_pylist(rows), path, row_group_size=5)
        synthetic.append(source.model_copy(update={"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}))
    # Production validation stays locked; synthetic bytes need synthetic checksums.
    monkeypatch.setattr(inspection, "load_sources", lambda path: synthetic)
    return data, synthetic

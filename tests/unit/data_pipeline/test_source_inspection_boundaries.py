import ast
from pathlib import Path

from data_pipeline.hashing import code_fingerprint, digest

ROOT = Path(__file__).resolve().parents[3]


def test_no_old_pipeline_or_later_phase_imports():
    forbidden = {"cleaning", "deduplication", "profiling", "schema", "pipeline", "sqlite3", "pandas",
                 "classifier", "taxonomy", "mining", "miner", "semantic", "matching", "scoring", "app",
                 "sentence_transformers", "transformers"}
    # Phase 4F explicitly owns the Mongo administrative bridge; the 4A boundary
    # continues to cover every other pipeline module.
    for path in (ROOT / "data_pipeline").glob("*.py"):
        if path.name == 'taxonomy_release_mongo.py':
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                assert not forbidden.intersection(name.split(".")), (path, name)
    for name in ("cleaning.py", "deduplication.py", "schema.py", "pipeline.py", "profiling.py"):
        assert not (ROOT / "data_pipeline" / name).exists()


def test_no_role_decisions_or_processed_corpus_fields(inspection_corpus):
    from data_pipeline.inspection import run_inspection

    data, _ = inspection_corpus
    result = run_inspection(data, offline=True)
    forbidden = {"role_group", "proposed_groups", "groups_proposed", "keep", "review", "outside",
                 "combined_text", "content_sha256", "quality_flags", "duplicate_groups"}
    def check(value):
        if isinstance(value, dict):
            assert not forbidden.intersection(value)
            for item in value.values():
                check(item)
        elif isinstance(value, list):
            for item in value:
                check(item)
    check(result)


def test_fingerprint_covers_all_current_modules():
    result = code_fingerprint()
    assert {p.name for p in (ROOT / "data_pipeline").glob("*.py")} <= set(result["files"])
    assert result["sha256"] == digest(result["files"])
    assert "cleaning.py" not in result["files"]

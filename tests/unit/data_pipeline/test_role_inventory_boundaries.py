import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_role_inventory_has_no_downstream_or_download_dependencies():
    forbidden = {"acquisition", "urllib", "requests", "httpx", "sentence_transformers", "semantic_service", "semantic",
                 "taxonomy", "jd_extractor", "cv_extractor", "matching", "scoring", "cleaning", "deduplication",
                 "sqlite3", "pandas", "sklearn", "app"}
    for path in (ROOT / "data_pipeline").glob("role_*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                assert not forbidden.intersection(name.split(".")), (path, name)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value not in {"job_description", "requirements", "description", "it_role_type",
                                          "main_programming_languages", "key_technologies", "job_industry"}, path


def test_cli_role_inventory_is_separate_from_inspection(monkeypatch, tmp_path, capsys):
    import data_pipeline.__main__ as cli
    import data_pipeline.role_inventory as module

    seen = []
    def inventory(data, *, progress):
        assert data == tmp_path
        seen.append("inventory")
        progress("[4B.1] ready")
    def inspection(data, *, offline, progress):
        assert offline and data == tmp_path
        seen.append("inspection")
    monkeypatch.setattr(module, "run_role_inventory", inventory)
    monkeypatch.setattr(cli, "run_inspection", inspection)
    cli.main(["role-inventory", "--data-dir", str(tmp_path)])
    cli.main(["inspect", "--offline", "--data-dir", str(tmp_path)])
    assert seen == ["inventory", "inspection"]
    assert "[4B.1] ready" in capsys.readouterr().out

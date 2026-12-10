import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3] / "app"


def imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield node.module or ""


def test_parser_has_no_persistence_or_business_engine_dependencies():
    forbidden = ("beanie", "motor", "pymongo", "fastapi", "app.models", "app.repositories",
                 "app.services.matching", "app.services.scoring", "app.services.taxonomy",
                 "app.domain.matching", "app.domain.scoring", "sentence_transformers")
    for path in (ROOT / "services" / "document_parser").glob("*.py"):
        for name in imports(path):
            assert not any(name == prefix or name.startswith(prefix + ".") for prefix in forbidden), (path, name)


def test_domain_does_not_import_parser():
    for path in (ROOT / "domain").glob("*.py"):
        assert not any("document_parser" in name for name in imports(path)), path

import ast
from pathlib import Path


def test_domain_does_not_depend_on_persistence_or_configuration():
    root = Path(__file__).resolve().parents[3] / "app" / "domain"
    forbidden = ("beanie", "motor", "pymongo", "bson", "fastapi", "app.models", "app.repositories", "app.core")
    for path in root.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not any(name == prefix or name.startswith(prefix + ".") for name in names for prefix in forbidden), path.name

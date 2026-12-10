
import ast
import importlib
from pathlib import Path

import pytest


@pytest.mark.parametrize("module", ["common", "document", "evidence", "entity", "requirement", "candidate", "matching", "scoring"])
def test_all_domain_modules_import(module):
    assert importlib.import_module(f"app.domain.{module}") is not None


def test_domain_import_boundary():
    root = Path(__file__).resolve().parents[3] / "app" / "domain"
    forbidden = {"fastapi", "beanie", "motor", "pymongo", "mongoengine"}
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert not forbidden.intersection(name.split(".")[0] for name in names), path.name

import ast
from pathlib import Path


def test_pure_services_have_no_engine_or_infrastructure_calls():
    root = Path(__file__).resolve().parents[3] / 'app' / 'services'
    # DTO imports from prior phases are permitted; engines and infrastructure are not.
    forbidden = ('pymongo', 'motor', 'beanie', 'fastapi', 'requests', 'sentence_transformers',
        'app.repositories', 'app.services.taxonomy', 'app.services.normalization',
        'app.services.matching.engine', 'app.services.scoring.engine', 'app.services.temporal_engine.engine')
    for folder in ('explanation', 'ranking'):
        for path in (root / folder).glob('*.py'):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    assert not (node.module or '').startswith(forbidden), path
                elif isinstance(node, ast.Import):
                    assert not any(alias.name.startswith(forbidden) for alias in node.names), path
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    assert node.func.attr not in ('match', 'score', 'calculate', 'save', 'insert_one', 'update_one'), path

import ast
from pathlib import Path


def test_http_routes_do_not_import_or_call_calculation_engines():
    root = Path(__file__).resolve().parents[3] / 'app' / 'api'
    forbidden = ('app.services.matching', 'app.services.scoring', 'app.services.ranking',
        'app.services.jd_extractor', 'app.services.cv_extractor', 'app.services.temporal_engine', 'app.services.explanation')
    for path in root.glob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or '').startswith(forbidden), path
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in ('score', 'rank', 'calculate', 'match'), path

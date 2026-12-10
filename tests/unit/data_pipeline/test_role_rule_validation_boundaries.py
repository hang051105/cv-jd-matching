import ast
import json
from pathlib import Path

import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.role_rule_proposals import load_proposed_rules

ROOT = Path(__file__).resolve().parents[3]


def test_validation_modules_only_consume_title_artifacts():
    modules = list((ROOT / 'data_pipeline').glob('role_validation_*.py')) + list((ROOT / 'data_pipeline').glob('role_rule_*.py'))
    forbidden = {'readers', 'acquisition', 'pyarrow', 'pandas', 'cleaning', 'deduplication', 'semantic', 'app', 'taxonomy', 'matching', 'scoring', 'sentence_transformers'}
    for path in modules:
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or '']
            else:
                names = []
            assert not any(set(name.split('.')) & forbidden for name in names), path
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value not in {'description', 'requirements', 'job_description', 'job_industry', 'KEEP', 'OUTSIDE', 'final_role', 'selected.parquet'}


@pytest.mark.parametrize('change', ['seventh_group', 'missing_reason', 'duplicate_id', 'invalid_regex', 'unbounded_review', 'threshold'])
def test_rule_config_rejects_invalid_contract(tmp_path, change):
    config = json.loads((ROOT / 'data/config/role_title_rules_v2.json').read_text(encoding='utf-8'))
    if change == 'seventh_group':
        config['rules'][0]['role_group'] = 'OTHER'
    elif change == 'missing_reason':
        del config['rules'][0]['reason']
    elif change == 'duplicate_id':
        config['rules'][1]['rule_id'] = config['rules'][0]['rule_id']
    elif change == 'invalid_regex':
        config['rules'][0]['pattern'] = '['
    elif change == 'unbounded_review':
        config['selection']['tail_max'] = 100000
    else:
        config['selection']['high_frequency_min'] = 6
    path = tmp_path / 'rules.json'
    path.write_text(json.dumps(config), encoding='utf-8')
    with pytest.raises(PipelineError):
        load_proposed_rules(path)

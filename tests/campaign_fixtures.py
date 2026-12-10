"""Small source-backed regressions, independent of campaign directories.

Historical deltas reconstruct the COMPLETE release against 4.2.0. Digest
checks cover every field, concept, ID and alias; no sampled preservation.
Ordinary behavior tests use the repository release, not these old candidates.
"""
import hashlib
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / 'tests/fixtures/campaign_regressions'
CURRENT_TAXONOMY = ROOT / 'data/taxonomy_runtime/taxonomy_v4.2.11.json'


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


@lru_cache
def fixture_data(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf8'))


def source_input(module, identifier):
    return fixture_data('inputs.json')['cases'][module][identifier]


def major_source_rows():
    return fixture_data('inputs.json')['cases']['test_jd_major_contexts']


def historical_release(version):
    data = fixture_data('historical_taxonomy_deltas.json')
    # The fixture records a Windows-style relative path; normalise it for Linux runs.
    base = json.loads((ROOT / data['base'].replace('\\', '/')).read_text(encoding='utf8'))
    assert _digest(base) == data['base_sha256'], 'Historical test baseline changed'
    patch = data['versions'][version]
    concepts = {c['concept_id']: c for c in base['concepts']
                if c['concept_id'] not in patch['removed_ids']}
    concepts.update({c['concept_id']: c for c in patch['replacements']})
    result = dict(patch['metadata'], concepts=[concepts[k] for k in
                  (patch['concept_order'] or list(concepts))])
    assert _digest(result) == patch['sha256'], 'Historical candidate reconstruction changed'
    return result

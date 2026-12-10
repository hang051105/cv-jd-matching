"""20/11/2026 JD069: one-item-per-line members under a knowledge list head."""
import asyncio
from pathlib import Path

import pytest

from app.services.jd_extractor.open_world import line_list_slots

ROOT = Path(__file__).resolve().parents[3]
LIST = ('Strong understanding of:\nComplex joins\nCommon Table Expressions (CTE)\nWindow Functions\n'
        'Query optimization\nData validation\nExperience working with large enterprise datasets.')


def test_line_list_stops_at_sentence():
    members = [LIST[s.start:s.end] for s in line_list_slots(LIST)]
    assert members == ['Complex joins', 'Common Table Expressions (CTE)', 'Window Functions',
                       'Query optimization', 'Data validation']
    assert line_list_slots('Complex joins\nWindow Functions') == []  # no list head


@pytest.fixture(scope='module')
def extractor():
    from scripts.benchmark_extraction import taxonomy_from
    from app.services.jd_extractor import JDExtractor
    return JDExtractor(asyncio.run(taxonomy_from(ROOT / 'data/taxonomy_runtime/taxonomy_v4.2.14.json')))


def surfaces(extractor, text):
    from scripts.evaluation_integrity import text_document
    result = extractor.extract(text_document('Requirements\n' + text), document_id='jd')
    return {m.surface: m.entity_type.value for m in result.mentions}


def test_unknown_members_with_technical_sibling_are_kept(extractor):
    found = surfaces(extractor, LIST)
    for name in ('Complex joins', 'Window Functions', 'Common Table Expressions (CTE)'):
        assert found.get(name) == 'TECHNICAL_SKILL'


def test_unknown_members_without_reviewed_sibling_are_not_typed(extractor):
    found = surfaces(extractor, 'Strong understanding of:\nfoo bar baz\nqux quux')
    assert 'foo bar baz' not in found and 'qux quux' not in found


def test_other_knowledge_heads_and_comma_members(extractor):
    # 20/11/2026 JD069/JD047: 'Strong expertise in:' and 'Solid experience in:' head their
    # one-item-per-line list; a line may hold several comma-separated members.
    found = surfaces(extractor, 'Strong expertise in:\nData Modeling\nCalculation Groups\nModel Optimization')
    assert {'Calculation Groups', 'Model Optimization'} <= set(found)
    found = surfaces(extractor, 'Solid experience in:\nAPI Testing\nRegression, Ad-hoc testing')
    assert 'Regression, Ad-hoc testing' not in found

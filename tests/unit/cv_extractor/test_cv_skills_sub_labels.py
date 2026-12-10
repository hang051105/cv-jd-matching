"""20/11/2026 CV069/CV060/CV006: sub-labels, wrapped items and industry labels in Skills."""
import asyncio
from pathlib import Path

import pytest

from app.domain.document import ParsedDocument
from app.services.cv_extractor import CVExtractor

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def extractor():
    from scripts.benchmark_extraction import taxonomy_from
    return CVExtractor(asyncio.run(taxonomy_from(ROOT / 'data/taxonomy_runtime/taxonomy_v4.2.14.json')))


def mentions(extractor, text):
    result = extractor.extract(ParsedDocument(canonical_text=text, parsing_method='TEXT'), document_id='cv')
    return {(' '.join(m.surface.split()), m.entity_type.value) for m in result.mentions}


def test_first_item_after_known_sub_label_is_kept(extractor):
    found = mentions(extractor, 'SKILLS\nSQL: Complex joins, CTEs, window functions\nPower BI: Semantic model, DAX')
    assert ('Complex joins', 'TECHNICAL_SKILL') in found
    assert ('Semantic model', 'TECHNICAL_SKILL') in found
    assert ('SQL', 'TECHNICAL_SKILL') in found


def test_wrapped_skills_item_is_joined(extractor):
    found = mentions(extractor, 'SKILLS\nPower BI: calculation groups, model\noptimisation\nKỹ thuật: Kiến trúc hệ\nthống, API')
    assert ('model optimisation', 'TECHNICAL_SKILL') in found
    assert ('Kiến trúc hệ thống', 'TECHNICAL_SKILL') in found
    assert ('optimisation', 'TECHNICAL_SKILL') not in found


def test_industry_label_inside_skills_types_industries(extractor):
    found = mentions(extractor, 'SKILLS\nLĩnh vực: Bảo hiểm')
    assert ('Bảo hiểm', 'INDUSTRY') in found
    assert not any(kind == 'TECHNICAL_SKILL' and 'Bảo hiểm' in surface for surface, kind in found)

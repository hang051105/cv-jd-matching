"""20/11/2026: the sub-label of a Skills line types its items (CV049/CV055/CV070/CV079)."""
import asyncio
from pathlib import Path

import pytest

from app.domain.document import ParsedDocument
from app.services.cv_extractor import CVExtractor
from app.services.cv_extractor.mentions import top_level_items

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def extractor():
    from scripts.benchmark_extraction import taxonomy_from
    return CVExtractor(asyncio.run(taxonomy_from(ROOT / 'data/taxonomy_runtime/taxonomy_v4.2.15.json')))


def found(extractor, line):
    result = extractor.extract(ParsedDocument(canonical_text='SKILLS\n' + line, parsing_method='TEXT'), document_id='cv')
    return {(m.surface, m.entity_type.value) for m in result.mentions}


def test_domain_label_items_are_industries(extractor):
    items = found(extractor, 'Domains: E-commerce, AdTech')
    assert ('E-commerce', 'INDUSTRY') in items and ('AdTech', 'INDUSTRY') in items
    assert not any(kind == 'TECHNICAL_SKILL' for _, kind in items)


def test_business_label_types_only_known_industries(extractor):
    items = found(extractor, 'Nghiệp vụ: Bán lẻ, tồn kho')
    assert ('Bán lẻ', 'INDUSTRY') in items and ('tồn kho', 'TECHNICAL_SKILL') in items


def test_people_label_drops_roles_and_team_sizes_keeps_soft_items(extractor):
    assert found(extractor, 'Phối hợp: BA, DE, DA, PM') == set()
    items = found(extractor, 'Leadership: Team of 4, coaching, prioritisation')
    assert ('prioritisation', 'SOFT_SKILL') in items
    assert not any('Team of 4' in surface for surface, _ in items)


def test_nested_label_and_parentheses(extractor):
    items = found(extractor, 'Nghiệp vụ: Ngân hàng số: chuyển khoản, thanh toán')
    assert not any(surface.endswith(':') for surface, _ in items)
    items = found(extractor, 'Collaboration: International teams (Singapore, Australia)')
    assert ('International teams', 'SOFT_SKILL') in items
    assert not any(surface in ('Singapore', 'Australia)', 'International teams (Singapore') for surface, _ in items)


def test_top_level_items_respect_and_recover_from_brackets():
    text = 'A (b, c), D'
    assert [text[a:b] for a, b in top_level_items(text)] == ['A (b, c)', ' D']
    text = '(component, props, state,'
    assert [text[a:b].strip() for a, b in top_level_items(text)] == ['(component', 'props', 'state']


def test_team_size_is_cut_but_the_leading_phrase_kept(extractor):
    items = found(extractor, 'Quản lý: Dẫn dắt nhóm 6 người, đàm phán')
    assert ('Dẫn dắt nhóm', 'SOFT_SKILL') in items


def test_open_bracket_line_continues_on_next_line(extractor):
    items = found(extractor, 'Ngôn ngữ: Python (thành\nthạo), SQL')
    assert not any(surface.strip() in ('thạo', 'thạo)') for surface, _ in items)
    assert ('Python', 'TECHNICAL_SKILL') in items


def test_summary_self_description_states_soft_skills(extractor):
    text = 'GIỚI THIỆU\nSinh viên năm cuối. Năng động, có trách nhiệm và sẵn sàng đi làm ngay.'
    result = extractor.extract(ParsedDocument(canonical_text=text, parsing_method='TEXT'), document_id='cv')
    soft = {m.surface: m.assertion.value for m in result.mentions if m.entity_type.value == 'SOFT_SKILL'}
    assert soft.get('Năng động') == 'STATED'

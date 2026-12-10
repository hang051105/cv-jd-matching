"""21/11/2026 review of the live drafts: heading variants that changed requiredness.

'Trách nhiệm chính' under 'Yêu cầu ứng viên' made nine duties REQUIRED, and
'ƯU TIÊN (NICE TO HAVE)' left five nice-to-have items REQUIRED.
"""
import pytest

from app.services.jd_extractor.structure import section_name


@pytest.mark.parametrize('text,expected', [
    ('Trách nhiệm chính', 'responsibilities'),
    ('Nhiệm vụ chính', 'responsibilities'),
    ('ƯU TIÊN (NICE TO HAVE)', 'preferred'),
    ('Ưu tiên (Nice to have)', 'preferred'),
    ('Yêu cầu (Requirements)', 'requirements'),
    ('Quyền lợi (Benefits)', 'benefits'),
])
def test_heading_variants(text, expected):
    assert section_name(text) == expected


@pytest.mark.parametrize('text', [
    'Python (Django)',            # a skill with a gloss is not a heading
    'Kinh nghiệm (từ 2 năm)',     # a requirement with a quantity note
])
def test_parenthetical_gloss_needs_same_section(text):
    assert section_name(text) is None


def _clauses(text):
    import asyncio
    from pathlib import Path
    from scripts.benchmark_extraction import taxonomy_from
    from scripts.evaluation_integrity import text_document
    from app.services.jd_extractor import JDExtractor
    taxonomy = asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.3.0.json')))
    version = JDExtractor(taxonomy).extract(text_document(text), document_id='t')
    return {c.evidence[0].text.split('\n')[0]: getattr(c.requiredness, 'value', c.requiredness) for c in version.requirement_clauses}


def test_main_duties_under_candidate_heading_are_responsibilities():
    clauses = _clauses('Yêu cầu ứng viên\nTrách nhiệm chính\nTạo các component VueJS tái sử dụng.\n'
                       'Yêu cầu bắt buộc\nNắm vững HTML5, CSS3, JavaScript.\n')
    assert clauses['Tạo các component VueJS tái sử dụng.'] == 'RESPONSIBILITY'
    assert clauses['Nắm vững HTML5, CSS3, JavaScript.'] == 'REQUIRED'
    assert 'Trách nhiệm chính' not in clauses


def test_glossed_nice_to_have_heading_makes_items_preferred():
    clauses = _clauses('Yêu cầu\nBiết Python cơ bản.\nƯU TIÊN (NICE TO HAVE)\n\n'
                       'Biết vector database cơ bản: Qdrant, Elasticsearch.\n')
    assert clauses['Biết Python cơ bản.'] == 'REQUIRED'
    assert clauses['Biết vector database cơ bản: Qdrant, Elasticsearch.'] == 'PREFERRED'

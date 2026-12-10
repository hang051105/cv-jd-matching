"""20/11/2026: Docker Tesseract output of CV072 (line art, headings without spaces)."""
import asyncio
from pathlib import Path

import pytest

from app.domain.document import ParsedDocument
from app.services.cv_extractor import CVExtractor
from app.services.cv_extractor.structure import heading, ocr_noise

ROOT = Path(__file__).resolve().parents[3]


def test_heading_without_ocr_spaces():
    assert heading('DỰÁN') == 'PROJECTS'
    assert heading('KỸNĂNG') == 'SKILLS'
    assert heading('KINH NGHIỆMLÀM VIỆC') == 'WORK_EXPERIENCE'
    assert heading('Dự án Data lake trên AWS') is None


def test_ocr_noise_keeps_text_and_phone_lines():
    assert ocr_noise('¬—————-—-_-__.___Ẻ.-')
    assert ocr_noise('—————c..GGGG')
    assert not ocr_noise('| 0900 000 072')
    assert not ocr_noise('Data Engineer (Fresher)')


@pytest.fixture(scope='module')
def extractor():
    from scripts.benchmark_extraction import taxonomy_from
    return CVExtractor(asyncio.run(taxonomy_from(ROOT / 'data/taxonomy_runtime/taxonomy_v4.2.14.json')))


def test_docker_ocr_cv072_keeps_current_role_and_project(extractor):
    doc = ParsedDocument.model_validate_json(
        (ROOT / 'tests/fixtures/ocr/cv072_docker_tesseract_output.json').read_text(encoding='utf-8'))
    result = extractor.extract(doc, document_id='CV072')
    names = {m.id: m.surface for m in result.mentions}
    roles = {(names.get(e.role_mention_id), e.start_date.raw) for e in result.employments}
    assert ('Data Engineer (Fresher)', 'T1/2026') in roles
    assert all(e.start_date.raw != 'T1/2025' for e in result.employments)  # the thesis project
    assert len(result.projects) == 1

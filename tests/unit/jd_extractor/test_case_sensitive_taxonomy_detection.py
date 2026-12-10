"""An alias rejected as an ordinary word must not create a taxonomy proposal."""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.6.json')))


@pytest.mark.parametrize('text', [
    'Things that will separate you from the rest: Knowledge in security testing.',
    'Collaborate with the rest of the team.',
    'REST APIs; share the findings with the rest of the team.',
])
def test_jd_ordinary_word_does_not_become_unresolved_technical_mention(runtime, text):
    result = JDExtractor(runtime).extract(text_document(text), document_id='word-boundary', input_context='REQUIREMENTS')
    assert not any(m.surface == 'rest' for m in result.mentions)
    if 'REST' in text:
        assert any(m.canonical_name in ('REST API', 'Representational State Transfer (REST)')
                   and text[m.evidence.start:m.evidence.end] == m.surface for m in result.mentions)


def test_cv_ordinary_word_does_not_create_unknown_skill(runtime):
    text = 'Experience\nSoftware Engineer at Example\n01/2020 - 12/2021\nShared results with the rest of the team.\nUsed REST.'
    result = CVExtractor(runtime).extract(text_document(text), document_id='cv-word-boundary')
    assert not any(m.surface == 'rest' for m in result.mentions)
    assert any(m.surface == 'REST' and m.canonical_name == 'Representational State Transfer (REST)' for m in result.mentions)

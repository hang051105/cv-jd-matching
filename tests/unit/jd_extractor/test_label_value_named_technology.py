"""16/11/2026: a 'X skills:' label must not discard named technologies in its value (JD050)."""
import asyncio
from pathlib import Path

import pytest

from app.domain.document import DocumentBlock, ParsedDocument
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from

TAXONOMY = Path(__file__).resolve().parents[3] / 'data/taxonomy_runtime/taxonomy_v4.2.12.json'


@pytest.fixture(scope='module')
def extractor():
    return JDExtractor(asyncio.run(taxonomy_from(TAXONOMY)))


def mentions(extractor, line):
    text = 'Nice-to-have\n' + line
    doc = ParsedDocument(raw_text=text, canonical_text=text, parsing_method='TEXT', sections=[], warnings=[],
                         blocks=[DocumentBlock(id='b0', start=0, end=len(text), text=text)])
    return {m.surface: m for m in extractor.extract(doc, document_id='jd').mentions}


def test_named_technologies_after_skill_label_keep_their_concepts(extractor):
    found = mentions(extractor, 'AI evaluation skills: experience evaluating LLM/AI output quality (e.g., building '
                     'eval datasets, LLM-as-a-judge, eval frameworks like Promptfoo, DeepEval, or Ragas) and testing '
                     'AI-powered products for accuracy, hallucination, and safety.')
    for name in ('Promptfoo', 'DeepEval', 'Ragas'):
        assert found[name].concept_id is not None, name
        assert 'SOURCE_LITERAL_OWNER' not in found[name].detection_reasons


@pytest.mark.parametrize('line', ['Testing skills: DeepEval.', 'AI evaluation skills: Python.'])
def test_short_label_value_keeps_named_technology(extractor, line):
    name = line.split(': ')[1].rstrip('.')
    assert mentions(extractor, line)[name].concept_id is not None


def test_label_still_owns_explanatory_prose(extractor):
    found = mentions(extractor, 'Communication skills: able to explain complex ideas clearly to clients.')
    assert list(found) == ['Communication skills']

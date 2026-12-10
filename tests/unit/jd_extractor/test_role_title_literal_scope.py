"""16/11/2026: a clean title outside the taxonomy scopes a duration (ROLE_TITLE_LITERAL_V1)."""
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


def experience(extractor, line):
    text = 'Requirements\n' + line
    doc = ParsedDocument(raw_text=text, canonical_text=text, parsing_method='TEXT', sections=[], warnings=[],
                         blocks=[DocumentBlock(id='b0', start=0, end=len(text), text=text)])
    out = extractor.extract(doc, document_id='jd')
    mentions = {m.id: m for m in out.mentions}
    return [(atom, mentions[atom.experience_constraint.role_mention_id]) for atom in out.requirement_atoms
            if atom.experience_constraint and atom.experience_constraint.role_mention_id]


def test_clean_title_is_scorable(extractor):
    (atom, role), = experience(extractor, '- 5+ years of experience as a Magento Developer.')
    assert role.concept_id is None and 'ROLE_TITLE_LITERAL' in role.detection_reasons
    assert atom.unsupported_scope is None


def test_lowercase_phrase_still_needs_review(extractor):
    found = experience(extractor, '- 5+ years of experience as gambling surveillance officers.')
    assert all(atom.unsupported_scope == 'ROLE_SPECIALIZATION_REQUIRES_SCOPE_REVIEW' for atom, role in found
               if role.concept_id is None)

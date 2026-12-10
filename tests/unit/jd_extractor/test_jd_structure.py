import ast
from pathlib import Path
import unicodedata

import pytest

from app.domain.document import ParsedDocument, ParsingMethod, DocumentSection, DocumentBlock
from app.domain.requirement import JDExtractionResult
from app.services.jd_extractor import JDExtractor


@pytest.mark.parametrize('heading,expected,importance', [
    ('Yêu cầu công việc', 'REQUIRED', 'NORMAL'), ('Nice-to-have tools', 'PREFERRED', 'LOW'),
    ('Trách nhiệm công việc', 'RESPONSIBILITY', None), ('Giới thiệu công ty', 'INFORMATIONAL', None),
    ('Quyền lợi', 'INFORMATIONAL', None),
])
def test_section_requiredness(extract, heading, expected, importance):
    result = extract(heading + '\nPython')
    clause = result.requirement_clauses[0]
    assert clause.requiredness == expected
    assert clause.importance == importance
    if expected in ('INFORMATIONAL', 'RESPONSIBILITY'):
        assert result.requirement_tree is None


def test_evidence_offsets_block_and_determinism(extract):
    text = 'Yêu cầu:\nTôi dùng Python và FastAPI'
    a, b = extract(text), extract(text)
    assert a == b
    assert a == JDExtractionResult.model_validate_json(a.model_dump_json())
    for mention in a.mentions:
        ev = mention.evidence
        assert text[ev.start:ev.end] == mention.surface == ev.text
        assert ev.block_id == 'b1' and ev.page == 1 and ev.section == 'requirements'
        assert ev.source_parent_id == a.requirement_clauses[0].id
    assert any(r.mandatory and not r.resolved for r in a.review_items)


def test_parsed_section_metadata_and_multiple_pages(taxonomy):
    text = 'Python và\nFastAPI'
    document = ParsedDocument(canonical_text=text, parsing_method=ParsingMethod.PDF_LAYOUT,
        blocks=[DocumentBlock(id='a', text='Python và\n', start=0, end=10, page=1),
                DocumentBlock(id='b', text='FastAPI', start=10, end=17, page=2)],
        sections=[DocumentSection(id='s', text=text, start=0, end=len(text), name='Requirements')])
    result = JDExtractor(taxonomy).extract(document, document_id='doc')
    assert result.requirement_clauses[0].expression.type == 'ALL_OF'
    assert [m.evidence.page for m in result.mentions] == [1, 2]
    assert [e.page for e in result.requirement_clauses[0].evidence] == [1, 2]


@pytest.mark.parametrize('source,canonical,method', [('Postgres', 'PostgreSQL', 'ALIAS'), ('Ｐｙｔｈｏｎ', 'Python', 'EXACT'),
                                                    ('Python', 'Python', 'EXACT')])
def test_taxonomy_surface_and_offsets(extract, source, canonical, method):
    text = 'Requirements\n' + source
    result = extract(text)
    mention = result.mentions[0]
    assert mention.surface == source
    assert mention.canonical_name == canonical
    assert mention.normalization_method == method
    assert text[mention.evidence.start:mention.evidence.end] == source
    assert result.taxonomy_version == 'test-published'


def test_combining_unicode_and_cross_type(extract):
    raw = unicodedata.normalize('NFD', 'Tài chính')
    result = extract('Requirements\nTốt nghiệp Đại học chuyên ngành ' + raw)
    major = next(m for m in result.mentions if m.entity_type == 'MAJOR')
    assert major.surface == raw and major.canonical_name == 'Tài chính'
    assert not any(m.entity_type == 'INDUSTRY' for m in result.mentions)
    industry = extract('Requirements\nKinh nghiệm trong ngành Tài chính')
    assert any(m.entity_type == 'INDUSTRY' for m in industry.mentions)
    unresolved = extract('Requirements\nTài chính')
    assert all(m.normalization_method == 'UNRESOLVED' for m in unresolved.mentions)
    assert unresolved.requirement_clauses[0].expression.type == 'AMBIGUOUS'


def test_unknown_capability_no_hallucination(extract):
    result = extract('Yêu cầu\nkhả năng truy vấn cơ sở dữ liệu')
    assert len(result.mentions) == 1
    assert result.mentions[0].entity_type == 'CAPABILITY'
    assert result.mentions[0].concept_id is None
    assert result.requirement_atoms[0].qualifier == 'GENERIC_CAPABILITY'
    assert result.mentions[0].normalization_method == 'UNRESOLVED'
    other = extract('Requirements\nExperience with QuantumDB')
    assert other.mentions[0].surface == 'QuantumDB'
    assert other.mentions[0].concept_id is None


def test_snapshot_pins_taxonomy(taxonomy):
    service = JDExtractor(taxonomy)
    taxonomy.version = 'other'
    taxonomy.by_canonical.clear()
    result = service.extract(ParsedDocument(canonical_text='Requirements\nPython', parsing_method='TEXT'), document_id='jd')
    assert result.taxonomy_version == 'test-published'
    assert result.mentions[0].canonical_name == 'Python'


def test_unknown_explicit_industry_kept_in_experience(extract, taxonomy):
    del taxonomy.by_canonical['INDUSTRY', 'b2b saas']
    result = JDExtractor(taxonomy).extract(ParsedDocument(canonical_text='Requirements\nCó ít nhất 3 năm kinh nghiệm BA trong B2B SaaS', parsing_method='TEXT'), document_id='unknown-industry')
    exp = result.requirement_atoms[0].experience_constraint
    industry = next(m for m in result.mentions if m.id == exp.industry_mention_id)
    assert industry.surface == 'B2B SaaS' and industry.concept_id is None


def test_no_shorter_technical_concept_substitution(taxonomy):
    del taxonomy.by_canonical['TECHNICAL_SKILL', 'node.js']
    taxonomy.by_canonical['TECHNICAL_SKILL', 'node'] = dict(concept_id='node', canonical='Node', entity_type='TECHNICAL_SKILL', aliases=[], group=None)
    result = JDExtractor(taxonomy).extract(ParsedDocument(canonical_text='Requirements\nNode.js / NestJS / or equivalent', parsing_method='TEXT'), document_id='node')
    assert result.mentions[0].surface == 'Node.js'
    assert result.mentions[0].concept_id is None
    assert result.requirement_tree.type == 'OPEN_ANY_OF'


def test_unresolved_responsibility_mentions_not_dropped(taxonomy):
    del taxonomy.by_canonical['TECHNICAL_SKILL', 'user story']
    del taxonomy.by_canonical['TECHNICAL_SKILL', 'use case']
    result = JDExtractor(taxonomy).extract(ParsedDocument(canonical_text='Responsibilities\nTham gia xây dựng User Story và Use Case', parsing_method='TEXT'), document_id='unknown-tools')
    assert [m.surface for m in result.mentions] == ['User Story', 'Use Case']
    assert all(m.normalization_method == 'UNRESOLVED' for m in result.mentions)
    assert result.requirement_clauses[0].requiredness == 'RESPONSIBILITY'
    assert result.requirement_tree is None


def test_context_prevents_single_type_cross_normalization(taxonomy):
    del taxonomy.by_canonical['MAJOR', 'tài chính']
    result = JDExtractor(taxonomy).extract(ParsedDocument(canonical_text='Requirements\nchuyên ngành Tài chính', parsing_method='TEXT'), document_id='major')
    assert result.mentions[0].entity_type == 'MAJOR'
    assert result.mentions[0].concept_id is None


def test_no_later_phase_or_file_database_work():
    root = Path(__file__).resolve().parents[3] / 'app/services/jd_extractor'
    forbidden = {'motor', 'pymongo', 'beanie', 'fitz', 'docx', 'sentence_transformers', 'scoring', 'matching', 'cv_extractor', 'data_pipeline'}
    for path in root.glob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else []
            assert all(not forbidden.intersection(name.split('.')) for name in names)

from app.services.document_parser import DocumentParserService
from app.services.jd_extractor.structure import segment, section_name


def test_rjdb_headings_have_explicit_sections():
    assert section_name('## Required Experience') == 'requirements'
    assert section_name('## Job Summary') == 'description'
    assert section_name('## Job title') == 'description'


def test_numbered_requirements_do_not_merge_without_periods():
    text = '## Required Skills\n1. Python\n2. SQL\n\n## Required Experience\nMinimum 2 years experience\n'
    document = DocumentParserService().parse_text(text).document
    spans = segment(document)
    assert [document.canonical_text[s.start:s.end] for s in spans] == ['1. Python', '2. SQL', 'Minimum 2 years experience']
    assert all(s.section == 'requirements' for s in spans)


def test_paragraph_boundary_is_preserved_but_wrapped_sentence_stays_together():
    text = 'Requirements\nKnowledge of Python\nand SQL\n\nGood communication\n'
    document = DocumentParserService().parse_text(text).document
    values = [document.canonical_text[s.start:s.end] for s in segment(document)]
    assert values == ['Knowledge of Python\nand SQL', 'Good communication']

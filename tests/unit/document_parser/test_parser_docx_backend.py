from io import BytesIO
from zipfile import ZipFile

import pytest

from app.domain.document import ParsingMethod
from app.services.document_parser import DocumentParserService
from app.services.document_parser.docx_parser import parse_docx
from app.services.document_parser.exceptions import InvalidDOCXError, UnsupportedFormatError


def test_docx_paragraph_unicode_and_order(parser_docx_factory):
    data = parser_docx_factory([("paragraph", "Tuyển dụng kỹ sư"), ("paragraph", "C++ C# .NET CI/CD Node.js")])
    result = DocumentParserService().parse_file(data, document_type="JD")
    assert result.document.canonical_text == "Tuyển dụng kỹ sư\n\nC++ C# .NET CI/CD Node.js"
    assert result.document.parsing_method == ParsingMethod.DOCX
    assert result.pages == ()
    assert all(b.page is None for b in result.document.blocks)
    assert result == DocumentParserService().parse_file(data, document_type="JD")


def test_docx_tables_follow_xml_order(parser_docx_factory):
    data = parser_docx_factory([("paragraph", "Before"), ("table", [["Công nghệ", "C++"], ["Nền tảng", ".NET"]]),
                                ("paragraph", "After")])
    result = parse_docx(data).document
    assert [b.text for b in result.blocks] == ["Before", "Công nghệ\tC++", "Nền tảng\t.NET", "After"]
    assert "DOCX_TABLE_PRESENT" in result.warnings
    assert result.raw_text == "Before\nCông nghệ\tC++\nNền tảng\t.NET\nAfter"
    for block in result.blocks:
        assert result.canonical_text[block.start:block.end] == block.text


def test_docx_merged_cells_are_not_duplicated():
    from docx import Document

    document = Document()
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "Unique merged content"
    output = BytesIO()
    document.save(output)
    result = parse_docx(output.getvalue()).document
    assert result.canonical_text.count("Unique merged content") == 1
    assert "DOCX_MERGED_CELLS" in result.warnings


def test_empty_docx_has_warning(parser_docx_factory):
    result = parse_docx(parser_docx_factory([])).document
    assert result.canonical_text == ""
    assert "EMPTY_TEXT" in result.warnings


def test_invalid_docx_archive_is_rejected():
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("random.txt", "Not a Word document")
    for data in (b"invalid", b"PK\x03\x04broken", output.getvalue()):
        with pytest.raises(InvalidDOCXError):
            parse_docx(data)


def test_cv_rejects_docx_even_with_pdf_filename(parser_docx_factory):
    with pytest.raises(UnsupportedFormatError):
        DocumentParserService().parse_file(parser_docx_factory([]), document_type="CV", original_filename="cv.pdf")

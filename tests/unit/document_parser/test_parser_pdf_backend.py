import pytest

from app.domain.document import ParsingMethod
from app.services.document_parser import DocumentParserService
from app.services.document_parser.exceptions import EncryptedPDFError, EmptyPDFError, InvalidPDFError, FormatMismatchError
from app.services.document_parser.pdf_parser import PDFParser


def test_pdf_single_column_preserves_spans_and_layout(parser_pdf_factory):
    data = parser_pdf_factory([[(40, 140, "Second paragraph"), (40, 60, "First paragraph")]])
    result = DocumentParserService().parse_file(data, document_type="CV")
    document = result.document
    assert document.canonical_text == "First paragraph\n\nSecond paragraph"
    assert document.parsing_method == ParsingMethod.PDF_LAYOUT
    assert [b.page for b in document.blocks] == [1, 1]
    assert [b.reading_order for b in result.layout] == [0, 1]
    assert all(b.bbox is not None for b in result.layout)
    assert document.canonical_text == "\n\n".join(b.text for b in document.blocks)
    for block in document.blocks:
        assert document.canonical_text[block.start:block.end] == block.text


def test_pdf_two_columns_finish_left_before_right(parser_pdf_factory):
    data = parser_pdf_factory([[(350, 60, "Right first"), (350, 140, "Right second"),
                                (40, 65, "Left first"), (40, 145, "Left second")]])
    service = DocumentParserService()
    result = service.parse_file(data, document_type="CV")
    assert result == service.parse_file(data, document_type="CV")
    assert result.pages[0].column_count == 2
    assert result.document.canonical_text == "Left first\n\nLeft second\n\nRight first\n\nRight second"
    assert result.document.raw_text.startswith("Right first")


def test_pdf_page_numbers_include_empty_pages(parser_pdf_factory):
    data = parser_pdf_factory([[(40, 60, "Page one")], [], [(40, 60, "Page three")]])
    result = DocumentParserService().parse_file(data, document_type="JD")
    assert [p.page for p in result.pages] == [1, 2, 3]
    assert [b.page for b in result.document.blocks] == [1, 3]
    assert "EMPTY_PAGE" in result.pages[1].warnings
    assert result.document.raw_text.count("\f") == 2


@pytest.mark.parametrize("scanned", [False, True])
def test_blank_or_image_only_pdf_warns_without_inventing_text(parser_pdf_factory, scanned):
    result = DocumentParserService().parse_file(parser_pdf_factory([[]], scanned=scanned), document_type="CV")
    assert result.document.canonical_text == ""
    assert result.document.blocks == []
    assert {"EMPTY_TEXT", "EMPTY_PAGE", "POSSIBLE_SCANNED_PDF", "OCR_NOT_CONFIGURED"} <= set(result.document.warnings)
    assert result.document.parsing_method != ParsingMethod.OCR


def test_invalid_and_encrypted_pdfs_are_typed_failures(parser_pdf_factory, parser_zero_page_pdf):
    parser = PDFParser()
    for data in (b"not pdf", b"%PDF-1.7\nmalformed"):
        with pytest.raises(InvalidPDFError):
            parser.parse(data)
    with pytest.raises(EmptyPDFError):
        parser.parse(parser_zero_page_pdf)
    with pytest.raises(EncryptedPDFError):
        parser.parse(parser_pdf_factory([[(40, 60, "Private")]], encrypted=True))


def test_signature_controls_format_not_filename(parser_pdf_factory):
    data = parser_pdf_factory([[(40, 60, "Actual PDF")]])
    result = DocumentParserService().parse_file(data, document_type="JD", original_filename="wrong.docx")
    assert "FILE_EXTENSION_MISMATCH" in result.document.warnings
    with pytest.raises(FormatMismatchError):
        DocumentParserService().parse_file(data, document_type="JD", file_format="DOCX")


def test_pdf_can_be_represented_by_existing_storage_model(parser_pdf_factory, offline_documents):
    from app.models.document import StoredDocument

    data = parser_pdf_factory([[(40, 60, "Stored PDF")]])
    result = DocumentParserService().parse_file(data, document_type="CV", original_filename="cv.pdf")
    stored = StoredDocument(**result.stored_document_fields(storage_path="uploads/cv.pdf"))
    assert stored.canonical_text == result.document.canonical_text
    assert stored.file_hash == result.file_hash
    assert len(stored.file_hash) == 64
    assert stored.parser_version == result.parser_version

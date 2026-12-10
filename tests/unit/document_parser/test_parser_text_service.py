import pytest

from app.domain.document import DocumentType, ParsingMethod
from app.models.document import StoredDocument
from app.services.document_parser.constants import PARSER_VERSION
from app.services.document_parser.exceptions import EmptyFileError, InvalidInputError, UnsupportedFormatError
from app.services.document_parser.service import DocumentParserService, binary_sha256


@pytest.mark.parametrize("raw", ["Python", "Line one\r\nLine two\rLine three", "  Keep indentation\n\nC++ / C#\n"])
def test_text_source_is_deterministic_and_preserves_raw(raw):
    service = DocumentParserService()
    first, second = service.parse_text(raw), service.parse_text(raw)
    assert first == second
    assert first.document.raw_text == raw
    assert first.document.parsing_method == ParsingMethod.TEXT
    assert first.file_hash is None and first.original_filename is None
    assert first.parser_version == PARSER_VERSION
    assert all(block.page is None for block in first.document.blocks)
    assert first.pages == ()
    for block in first.document.blocks:
        assert first.document.canonical_text[block.start:block.end] == block.text


@pytest.mark.parametrize("raw", ["", "  \r\n\t"])
def test_empty_text_returns_warning_not_fabricated_content(raw):
    result = DocumentParserService().parse_text(raw)
    assert result.document.raw_text == raw
    assert result.document.canonical_text == ""
    assert result.document.blocks == [] and result.document.sections == []
    assert "EMPTY_TEXT" in result.document.warnings


def test_controls_warning_is_stable():
    result = DocumentParserService().parse_text("C++\x00")
    assert result.document.canonical_text == "C++"
    assert result.document.warnings == ["CONTROL_CHARACTERS_REMOVED"]


def test_text_stored_document_compatibility_without_fake_upload(offline_documents):
    result = DocumentParserService().parse_text("JD: C++ / C# / .NET")
    stored = StoredDocument(**result.stored_document_fields())
    assert stored.document_type == DocumentType.JD
    assert stored.raw_text == result.document.raw_text
    assert stored.canonical_text == result.document.canonical_text
    assert stored.file_hash is None and stored.storage_path is None and stored.original_filename is None
    assert stored.parser_version == PARSER_VERSION
    with pytest.raises(InvalidInputError):
        result.stored_document_fields(storage_path="fake-upload.txt")


def test_generic_section_does_not_assign_cv_or_jd_semantics():
    result = DocumentParserService().parse_text("REQUIRED:\nPython\nEDUCATION:\nUniversity")
    assert [section.name for section in result.document.sections] == ["Document"]
    assert all(block.section == "Document" for block in result.document.blocks)


def test_cv_cannot_be_pasted_text():
    with pytest.raises(UnsupportedFormatError):
        DocumentParserService().parse_text("CV", document_type=DocumentType.CV)


def test_sha256_is_stable_content_based_and_not_python_hash():
    assert binary_sha256(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert binary_sha256(bytes([97, 98, 99])) == binary_sha256(b"abc")
    assert binary_sha256(b"abd") != binary_sha256(b"abc")


@pytest.mark.parametrize("data,error", [(b"", EmptyFileError), ("not bytes", InvalidInputError), (b"hello", UnsupportedFormatError)])
def test_file_input_failures_are_typed(data, error):
    with pytest.raises(error):
        DocumentParserService().parse_file(data, document_type="JD", original_filename="looks-valid.pdf")

import pytest

from app.domain.document import ParsingMethod
from app.services.document_parser import DocumentParserService
from app.services.document_parser.ocr import PyMuPDFOCRBackend
from app.services.document_parser.exceptions import OCRUnavailableError


class FakeOCR:
    def __init__(self, blocks=(), error=None):
        self.blocks = list(blocks)
        self.error = error
        self.calls = 0

    def extract_blocks(self, page):
        self.calls += 1
        if self.error:
            raise self.error
        return self.blocks


def test_ocr_method_requires_actual_recovered_text(parser_pdf_factory):
    backend = FakeOCR([(30, 30, 300, 60, "Recovered Unicode tiếng Việt\n", 0, 0)])
    result = DocumentParserService(ocr_backend=backend).parse_file(parser_pdf_factory([[]], scanned=True), document_type="CV")
    assert backend.calls == 1
    assert result.document.canonical_text == "Recovered Unicode tiếng Việt"
    assert result.document.parsing_method == ParsingMethod.OCR
    assert result.pages[0].native_text == ""
    assert result.pages[0].ocr_text == "Recovered Unicode tiếng Việt\n"
    assert "OCR_APPLIED" in result.document.warnings


@pytest.mark.parametrize("error,warning", [(None, "OCR_NO_IMPROVEMENT"), (RuntimeError("missing runtime"), "OCR_UNAVAILABLE")])
def test_ocr_failure_keeps_native_method_and_content(parser_pdf_factory, error, warning):
    backend = FakeOCR(error=error)
    result = DocumentParserService(ocr_backend=backend).parse_file(parser_pdf_factory([[]]), document_type="CV")
    assert result.document.parsing_method == ParsingMethod.PDF_LAYOUT
    assert result.document.canonical_text == ""
    assert warning in result.document.warnings


def test_native_text_does_not_invoke_ocr(parser_pdf_factory):
    backend = FakeOCR(error=AssertionError("OCR should not be called"))
    DocumentParserService(ocr_backend=backend).parse_file(
        parser_pdf_factory([[(30, 60, "Sufficient native text content for this document")]]), document_type="CV")
    assert backend.calls == 0


@pytest.fixture
def no_tesseract_cli(monkeypatch):
    # These contracts cover the MuPDF OCR path; hosts with the Tesseract CLI
    # (the Docker image) would otherwise take the CLI path first.
    import app.services.document_parser.ocr as ocr
    monkeypatch.setattr(ocr.shutil, 'which', lambda name: None)


def test_optional_adapter_passes_configuration_without_real_ocr(no_tesseract_cli):
    class Page:
        def get_textpage_ocr(self, **kwargs):
            assert kwargs == {"language": "eng", "dpi": 200, "full": True, "tessdata": "local-data"}
            return "fake-textpage"

        def get_text(self, mode, **kwargs):
            assert mode == "blocks"
            assert kwargs == {"textpage": "fake-textpage", "sort": False}
            return []

    assert PyMuPDFOCRBackend(language="eng", dpi=200, tessdata="local-data").extract_blocks(Page()) == []


def test_optional_adapter_wraps_runtime_error(no_tesseract_cli):
    class Page:
        def get_textpage_ocr(self, **kwargs):
            raise RuntimeError("No language data")

    with pytest.raises(OCRUnavailableError):
        PyMuPDFOCRBackend().extract_blocks(Page())

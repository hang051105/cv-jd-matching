from hashlib import sha256
from pathlib import PurePath

from app.domain.document import DocumentType

from .constants import ParserWarning
from .docx_parser import parse_docx
from .exceptions import EmptyFileError, FormatMismatchError, InvalidInputError, UnsupportedFormatError
from .ocr import OCRBackend
from .pdf_parser import PDFParser, has_pdf_signature
from .text_parser import parse_text
from .types import FileFormat, ParseResult
from .limits import MAX_UPLOAD_BYTES
from .exceptions import UploadTooLargeError


def binary_sha256(data: bytes) -> str:
    if not isinstance(data, bytes):
        raise InvalidInputError("Binary input must be bytes")
    return sha256(data).hexdigest()


def _document_type(value) -> DocumentType:
    try:
        return DocumentType(value)
    except (ValueError, TypeError) as exc:
        raise InvalidInputError("Expected document_type CV or JD") from exc


class DocumentParserService:
    """In-memory facade. No storage writes, database calls, or network access."""

    def __init__(self, *, ocr_backend: OCRBackend | None = None, min_pdf_text_characters: int = 20):
        self.pdf_parser = PDFParser(ocr_backend=ocr_backend, min_text_characters=min_pdf_text_characters)

    def parse_text(self, raw_jd_text: str, *, document_type: DocumentType = DocumentType.JD) -> ParseResult:
        kind = _document_type(document_type)
        if kind != DocumentType.JD:
            raise UnsupportedFormatError("CV input supports PDF only")
        content = parse_text(raw_jd_text)
        return ParseResult(content.document, kind, layout=content.layout, pages=content.pages)

    def parse_file(self, data: bytes, *, document_type: DocumentType, original_filename: str | None = None,
                   file_format: FileFormat | None = None) -> ParseResult:
        kind = _document_type(document_type)
        if not isinstance(data, bytes):
            raise InvalidInputError("Uploaded file content must be bytes")
        if not data:
            raise EmptyFileError("Uploaded file is empty")
        if len(data) > MAX_UPLOAD_BYTES:
            raise UploadTooLargeError('File exceeds 10 MiB')
        if original_filename is not None and not isinstance(original_filename, str):
            raise InvalidInputError("original_filename must be a string or None")
        if has_pdf_signature(data):
            detected = FileFormat.PDF
        elif data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            detected = FileFormat.DOCX  # The DOCX parser validates the actual package.
        else:
            raise UnsupportedFormatError("File is neither a PDF nor a DOCX package")
        if file_format is not None:
            try:
                expected = FileFormat(file_format)
            except (ValueError, TypeError) as exc:
                raise UnsupportedFormatError("Expected file_format PDF or DOCX") from exc
            if expected != detected:
                raise FormatMismatchError("Declared format does not match file signature")
        if kind == DocumentType.CV and detected != FileFormat.PDF:
            raise UnsupportedFormatError("CV input supports PDF only")
        content = self.pdf_parser.parse(data) if detected == FileFormat.PDF else parse_docx(data)
        if original_filename is not None and PurePath(original_filename).suffix.lower() != f".{detected.value.lower()}":
            content.document.warnings.append(ParserWarning.FILE_EXTENSION_MISMATCH.value)
        return ParseResult(content.document, kind, file_hash=binary_sha256(data), original_filename=original_filename,
                           layout=content.layout, pages=content.pages)

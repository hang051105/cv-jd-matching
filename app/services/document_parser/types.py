from dataclasses import dataclass, field
from enum import Enum

from app.domain.document import DocumentType, ParsedDocument, ParsingMethod

from .constants import PARSER_VERSION
from .exceptions import InvalidInputError


class FileFormat(str, Enum):
    PDF = "PDF"
    DOCX = "DOCX"


@dataclass(frozen=True)
class SourceBlock:
    text: str
    source_index: int
    page: int | None = None
    bbox: tuple[float, float, float, float] | None = None
    column: int | None = None
    story: str | None = None


@dataclass(frozen=True)
class BlockLayout:
    block_id: str
    page: int | None
    bbox: tuple[float, float, float, float] | None
    source_index: int
    reading_order: int
    story: str | None = None


@dataclass(frozen=True)
class PageMetadata:
    page: int  # One-based physical PDF page; never inferred for DOCX/TEXT.
    width: float
    height: float
    column_count: int
    parsing_method: ParsingMethod
    warnings: tuple[str, ...] = ()
    native_text: str = ""
    ocr_text: str | None = None
    has_images: bool = False


@dataclass(frozen=True)
class ParsedContent:
    document: ParsedDocument
    layout: tuple[BlockLayout, ...] = ()
    pages: tuple[PageMetadata, ...] = ()


@dataclass(frozen=True)
class ParseResult:
    document: ParsedDocument
    document_type: DocumentType
    file_hash: str | None = None
    original_filename: str | None = None
    layout: tuple[BlockLayout, ...] = ()
    pages: tuple[PageMetadata, ...] = ()
    parser_version: str = field(default=PARSER_VERSION, init=False)

    def stored_document_fields(self, *, storage_path: str | None = None) -> dict:
        """Pure mapping, not a persistence operation or file-storage implementation.

        A future workflow passes this to StoredDocument then DocumentRepository.
        bbox/page diagnostics remain sidecar metadata, not new database fields.
        """
        if self.document.parsing_method == ParsingMethod.TEXT and storage_path is not None:
            raise InvalidInputError("TEXT has no uploaded binary storage_path")
        return {
            **self.document.model_dump(),
            "document_type": self.document_type,
            "original_filename": self.original_filename,
            "storage_path": storage_path,
            "file_hash": self.file_hash,
            "parser_version": self.parser_version,
        }

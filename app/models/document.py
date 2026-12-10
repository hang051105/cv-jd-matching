from pydantic import Field, model_validator
from pymongo import ASCENDING, IndexModel

from app.domain.document import DocumentBlock, DocumentSection, DocumentType, ParsedDocument, ParsingMethod

from .base import BaseDocument


class StoredDocument(BaseDocument):
    document_type: DocumentType
    original_filename: str | None = None
    storage_path: str | None = None
    file_hash: str | None = None
    raw_text: str | None = None
    canonical_text: str | None = None
    blocks: list[DocumentBlock] = Field(default_factory=list)
    sections: list[DocumentSection] = Field(default_factory=list)
    parsing_method: ParsingMethod | None = None
    parser_version: str | None = None
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_parsed_data(self) -> "StoredDocument":
        if self.canonical_text is None:
            if self.blocks or self.sections or self.parsing_method is not None:
                raise ValueError("Parsed fields require canonical_text")
        else:
            if self.parsing_method is None or not self.parser_version:
                raise ValueError("Parsed text requires parsing_method and parser_version")
            ParsedDocument(
                raw_text=self.raw_text, canonical_text=self.canonical_text,
                blocks=self.blocks, sections=self.sections,
                parsing_method=self.parsing_method, warnings=self.warnings,
            )
        return self

    class Settings(BaseDocument.Settings):
        name = "documents"
        indexes = [IndexModel([("file_hash", ASCENDING)], name="ix_document_hash")]

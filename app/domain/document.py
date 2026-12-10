"""Parser output contracts only; this module does not parse documents."""

from enum import Enum
from typing import Annotated

from pydantic import Field, model_validator

from .common import DomainModel, Identifier


class ParsingMethod(str, Enum):
    TEXT = "TEXT"
    PDF_TEXT = "PDF_TEXT"
    PDF_LAYOUT = "PDF_LAYOUT"
    DOCX = "DOCX"
    OCR = "OCR"


class DocumentType(str, Enum):
    JD = "JD"
    CV = "CV"


class DocumentSpan(DomainModel):
    id: Identifier
    text: str
    start: Annotated[int, Field(strict=True, ge=0)]
    end: Annotated[int, Field(strict=True, ge=0)]

    @model_validator(mode="after")
    def validate_offsets(self) -> "DocumentSpan":
        if self.end < self.start or self.end - self.start != len(self.text):
            raise ValueError("Invalid document span")
        return self


class DocumentBlock(DocumentSpan):
    page: int | None = None
    section: str | None = None
    column: int | None = None


class DocumentSection(DocumentSpan):
    name: str
    block_ids: list[str] = Field(default_factory=list)


class ParsedDocument(DomainModel):
    raw_text: str | None = None
    canonical_text: str
    blocks: list[DocumentBlock] = Field(default_factory=list)
    sections: list[DocumentSection] = Field(default_factory=list)
    parsing_method: ParsingMethod
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_source_spans(self) -> "ParsedDocument":
        for span in [*self.blocks, *self.sections]:
            if span.end > len(self.canonical_text) or self.canonical_text[span.start:span.end] != span.text:
                raise ValueError("Document span must equal canonical_text[start:end]")
        return self

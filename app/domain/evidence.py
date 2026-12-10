"""Evidence offsets use Python Unicode code points, zero-based/end-exclusive."""

from typing import Annotated, Mapping

from pydantic import Field, ValidationInfo, model_validator

from .common import DomainModel, Identifier, UnitInterval


class Evidence(DomainModel):
    document_id: Identifier
    text: str
    start: Annotated[int, Field(strict=True, ge=0)]
    end: Annotated[int, Field(strict=True, ge=0)]
    section: str | None = None
    block_id: str | None = None
    page: int | None = None
    source_parent_id: str | None = None
    extraction_confidence: UnitInterval | None = None

    @model_validator(mode="after")
    def validate_span(self, info: ValidationInfo) -> "Evidence":
        if self.end < self.start or self.end - self.start != len(self.text):
            raise ValueError("Evidence offsets must match text length in Unicode code points")
        if info.context is not None and "canonical_texts" in info.context:
            self.validate_against(info.context["canonical_texts"])
        return self

    def validate_against(self, canonical_texts: Mapping[str, str]) -> "Evidence":
        """Check source identity and exact slice; missing source is an error.

        Without source text construction only validates span structure. Pass
        context={"canonical_texts": {document_id: text}} to model_validate to
        check nested evidence too. This context is deliberately not serialized.
        """
        if self.document_id not in canonical_texts:
            raise ValueError(f"Missing canonical text for document {self.document_id}")
        source = canonical_texts[self.document_id]
        if self.end > len(source) or source[self.start:self.end] != self.text:
            raise ValueError("Evidence must equal canonical_text[start:end]")
        return self

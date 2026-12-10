import pytest
from pydantic import ValidationError

from app.domain.document import DocumentBlock, DocumentSection, ParsedDocument, ParsingMethod


@pytest.mark.parametrize("method", list(ParsingMethod))
def test_document_round_trip(method):
    document = ParsedDocument(
        canonical_text="Python", parsing_method=method,
        blocks=[DocumentBlock(id="b", text="Python", start=0, end=6, page=1)],
        sections=[DocumentSection(id="s", name="Skills", text="Python", start=0, end=6, block_ids=["b"])],
        warnings=["source warning"],
    )
    assert ParsedDocument.model_validate_json(document.model_dump_json()) == document


@pytest.mark.parametrize("text,start,end", [("Django", 0, 6), ("Python", 1, 7)])
def test_wrong_document_slice_rejected(text, start, end):
    with pytest.raises(ValidationError):
        ParsedDocument(canonical_text="Python", parsing_method="TEXT",
                       blocks=[DocumentBlock(id="b", text=text, start=start, end=end)])


def test_empty_document_is_representable_for_parser_warnings():
    result = ParsedDocument(canonical_text="", parsing_method="OCR", warnings=["No text found"])
    assert result.blocks == []

import pytest

from app.domain.evidence import Evidence
from app.services.document_parser.canonicalizer import canonicalize_text
from app.services.document_parser.exceptions import InvalidInputError
from app.services.document_parser.service import DocumentParserService


def test_document_newlines_unicode_and_technical_punctuation():
    raw = "To\u0302i du\u0300ng C++\r\nC#\r.NET\nCI/CD\nNode.js"
    assert canonicalize_text(raw) == "Tôi dùng C++\nC#\n.NET\nCI/CD\nNode.js"
    assert canonicalize_text("  Full-Stack\t.NET  ") == "  Full-Stack\t.NET  "


def test_nfc_is_stable_without_taxonomy_compatibility_folding_or_lowercase():
    text = "ＡＢＣ Straße Node.js"
    canonical = canonicalize_text(text)
    assert canonical == text
    assert canonicalize_text(canonical) == canonical


def test_controls_removed_but_line_breaks_tabs_and_emoji_joiners_retained():
    assert canonicalize_text("A\x00B\x01\tC\fD\vE\u2028F\u2029G") == "AB\tC\nD\nE\nF\nG"
    assert canonicalize_text("\U0001f469\u200d\U0001f4bb") == "\U0001f469\u200d\U0001f4bb"


def test_evidence_offsets_reference_canonical_not_raw_or_utf8():
    raw = "To\u0302i du\u0300ng Python\r\nC++"
    result = DocumentParserService().parse_text(raw)
    canonical = result.document.canonical_text
    start = canonical.index("Python")
    evidence = Evidence.model_validate(dict(document_id="jd", text="Python", start=start, end=start + len("Python")),
                                       context={"canonical_texts": {"jd": canonical}})
    assert start == 9
    assert canonical[evidence.start:evidence.end] == evidence.text
    assert evidence.start != raw.index("Python")
    assert evidence.start != len(canonical[:start].encode("utf-8"))
    assert result.document.raw_text == raw


@pytest.mark.parametrize("value", [None, b"text", 123, "bad\ud800text"])
def test_invalid_unicode_input_has_typed_failure(value):
    with pytest.raises(InvalidInputError):
        canonicalize_text(value)

import pytest
from pydantic import ValidationError

from app.domain.evidence import Evidence


def test_unicode_code_points_and_end_exclusive_offsets():
    source = "Tôi dùng Python"
    start = source.index("Python")
    evidence = Evidence.model_validate(
        {"document_id": "cv", "text": "Python", "start": start, "end": start + len("Python")},
        context={"canonical_texts": {"cv": source}},
    )
    assert evidence.start == source.index("Python") == 9
    assert evidence.end == source.index("Python") + len("Python") == 15
    assert source[evidence.start:evidence.end] == evidence.text == "Python"
    assert evidence.validate_against({"cv": source}) is evidence


def test_unicode_offsets_are_not_utf8_byte_offsets():
    source = "\U0001f600 Tôi dùng Python"
    text = "Python"
    start = source.index(text)
    byte_start = source.encode("utf-8").index(text.encode("utf-8"))
    assert byte_start != start

    evidence = Evidence.model_validate(
        {"document_id": "cv", "text": text, "start": start, "end": start + len(text)},
        context={"canonical_texts": {"cv": source}},
    )
    assert evidence.start == source.index(text)
    assert evidence.end == start + len(text)
    assert source[evidence.start:evidence.end] == text

    with pytest.raises(ValidationError):
        Evidence.model_validate(
            {"document_id": "cv", "text": text, "start": byte_start, "end": byte_start + len(text)},
            context={"canonical_texts": {"cv": source}},
        )


@pytest.mark.parametrize("changes", [
    {"start": -1}, {"end": 5}, {"start": 7}, {"start": 0.5},
    {"start": True}, {"extraction_confidence": -0.1},
    {"extraction_confidence": 1.1}, {"extraction_confidence": float("nan")},
])
def test_invalid_evidence(changes):
    payload = {"document_id": "cv", "text": "Python", "start": 0, "end": 6}
    with pytest.raises(ValidationError):
        Evidence.model_validate(payload | changes)


@pytest.mark.parametrize("sources", [{}, {"other": "Python"}, {"cv": "Py"}, {"cv": "Django"}])
def test_source_must_exist_and_match_exactly(sources):
    with pytest.raises(ValidationError):
        Evidence.model_validate(
            {"document_id": "cv", "text": "Python", "start": 0, "end": 6},
            context={"canonical_texts": sources},
        )


def test_empty_slice_and_optional_metadata_are_preserved():
    evidence = Evidence(document_id="cv", text="", start=0, end=0)
    evidence.validate_against({"cv": ""})
    assert evidence.page is None
    assert evidence.extraction_confidence is None


def test_serialization(evidence):
    assert Evidence.model_validate_json(evidence.model_dump_json()) == evidence

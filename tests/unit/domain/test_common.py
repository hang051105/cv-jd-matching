import pytest
from pydantic import ValidationError

from app.domain.common import CandidateAssertion, DatePrecision, DateValue


def test_candidate_assertion_exact_vocabulary():
    assert {item.value for item in CandidateAssertion} == {
        "USED", "STATED", "LEARNING", "ASPIRATIONAL", "NEGATED", "OBTAINED",
        "PREPARING", "STUDYING", "UNKNOWN",
    }
    with pytest.raises(ValueError):
        CandidateAssertion("EXPERIENCED")


@pytest.mark.parametrize("payload", [
    {"raw": "2022", "year": 2022, "precision": "YEAR"},
    {"raw": "03/2022", "year": 2022, "month": 3, "precision": "MONTH"},
    {"raw": "29/02/2024", "year": 2024, "month": 2, "day": 29, "precision": "DAY"},
    {"raw": "?", "precision": "UNKNOWN"},
    {"raw": "Present", "precision": "UNKNOWN", "is_present": True},
])
def test_date_precision_round_trip(payload):
    value = DateValue.model_validate(payload)
    assert value.precision.value == payload["precision"]
    assert DateValue.model_validate_json(value.model_dump_json()) == value


def test_year_only_does_not_invent_month_or_day():
    value = DateValue(raw="2022", year=2022, precision=DatePrecision.YEAR)
    assert value.month is None and value.day is None


@pytest.mark.parametrize("payload", [
    {"precision": "YEAR"},
    {"precision": "YEAR", "year": 2022, "month": 1},
    {"precision": "MONTH", "year": 2022},
    {"precision": "DAY", "year": 2023, "month": 2, "day": 29},
    {"precision": "DAY", "year": 2024, "month": 4, "day": 31},
    {"precision": "MONTH", "year": 2022, "month": 13},
    {"precision": "UNKNOWN", "year": 2022},
    {"precision": "YEAR", "year": 2022, "is_present": True},
    {"precision": "YEAR", "year": True},
])
def test_inconsistent_dates_rejected(payload):
    with pytest.raises(ValidationError):
        DateValue.model_validate({"raw": "source", **payload})

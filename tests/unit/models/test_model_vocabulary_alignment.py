import pytest
from beanie import PydanticObjectId
from pydantic import ValidationError

from app.models.language_conversion import CEFRLevel, LanguageConversionMapping, LanguageConversionStatus, LanguageConversionTable
from app.models.matching_result import MatchingResult
from app.models.taxonomy import TaxonomyConcept, TaxonomyVersion, TaxonomyVersionStatus
from app.models.user import AccountStatus, User


pytestmark = pytest.mark.usefixtures("offline_documents")


def test_active_result_default_and_history_round_trip():
    oid = PydanticObjectId()
    result = MatchingResult(application_id=oid, submission_id=oid, job_version_id=oid, cv_extraction_id=oid,
                            required_score=0, preferred_score=0, final_score=0, taxonomy_version="t1", language_conversion_version="l1",
                            jd_extractor_version="jd1", cv_extractor_version="cv1", matcher_version="m1", active_scoring_config_version=1,
                            jd_text_hash="jd", cv_text_hash="cv")
    assert result.is_active is True
    history = MatchingResult.model_validate(result.model_dump() | {"is_active": False})
    assert MatchingResult.model_validate_json(history.model_dump_json()).is_active is False
    with pytest.raises(ValidationError):
        MatchingResult.model_validate(result.model_dump() | {"is_active": "true"})


def test_account_exact_vocabulary_and_admin_seed_representation():
    assert {item.value for item in AccountStatus} == {"PENDING", "APPROVED", "DISABLED", "REJECTED"}
    admin = User(name="Admin", email="admin@example.test", password_hash="hash", role="ADMIN", account_status="APPROVED")
    assert admin.account_status == AccountStatus.APPROVED
    for status in AccountStatus:
        record = User.model_validate(admin.model_dump() | {"account_status": status})
        assert User.model_validate_json(record.model_dump_json()).account_status == status
    with pytest.raises(ValidationError):
        User.model_validate(admin.model_dump() | {"account_status": "ACTIVE"})


def test_taxonomy_exact_vocabulary_and_default():
    assert {item.value for item in TaxonomyVersionStatus} == {"DRAFT", "VALIDATED", "PUBLISHED", "DEPRECATED", "DISCARDED"}
    version = TaxonomyVersion(version="t1", fingerprint="hash", concept_count=0)
    assert version.status == TaxonomyVersionStatus.DRAFT
    for status in TaxonomyVersionStatus:
        assert TaxonomyVersion.model_validate(version.model_dump() | {"status": status}).status == status
    with pytest.raises(ValidationError):
        TaxonomyVersion.model_validate(version.model_dump() | {"status": "READY"})


def test_mapping_schema_and_table_round_trip_without_default_conversion_data():
    # User-supplied example is test data only; no model defaults define score mappings.
    mapping = LanguageConversionMapping(test_name="IELTS", min_score=5.5, max_score=6.5,
                                        min_inclusive=True, max_inclusive=True, cefr_level="B2")
    assert mapping.cefr_level == CEFRLevel.B2
    table = LanguageConversionTable(version="l1", source="User example for schema validation", mappings=[mapping])
    assert table.status == LanguageConversionStatus.DRAFT
    assert LanguageConversionTable.model_validate_json(table.model_dump_json()) == table
    assert {status.value for status in LanguageConversionStatus} == {"DRAFT", "VALIDATED", "PUBLISHED", "DEPRECATED"}
    assert LanguageConversionTable(version="empty", source="Test", mappings=[]).mappings == []
    with pytest.raises(ValidationError):
        LanguageConversionTable(version="missing", mappings=[])


@pytest.mark.parametrize("changes", [
    {"min_score": 7}, {"max_score": float("inf")}, {"min_score": float("nan")},
    {"cefr_level": "B3"}, {"test_name": " "}, {"min_inclusive": "yes"},
    {"min_score": 6.5, "min_inclusive": False},
])
def test_invalid_conversion_mapping_rejected(changes):
    payload = dict(test_name="Example", min_score=5.5, max_score=6.5, min_inclusive=True, max_inclusive=True, cefr_level="B2")
    with pytest.raises(ValidationError):
        LanguageConversionMapping.model_validate(payload | changes)


@pytest.mark.parametrize("canonical,lookup", [
    ("  Ｃ＋＋  ", "c++"), ("C#", "c#"), (".NET", ".net"), ("CI/CD", "ci/cd"),
    ("Node.js", "node.js"), ("Full-Stack", "full-stack"),
    ("  Straße\u00a0  DATA\tEngineer  ", "strasse data engineer"),
])
def test_canonical_key_policy_preserves_technical_punctuation(canonical, lookup):
    concept = TaxonomyConcept(concept_id="id", taxonomy_version="t1", entity_type="TECHNICAL_SKILL", canonical=canonical,
                              normalized_canonical=lookup, provenance={}, review={})
    assert concept.canonical == canonical
    assert concept.normalized_canonical == lookup


@pytest.mark.parametrize("canonical,bad_lookup", [("C++", "c"), ("C#", "c"), (".NET", "net"),
                                                 ("CI/CD", "cicd"), ("Node.js", "nodejs"), ("Straße", "straße")])
def test_nonconforming_canonical_lookup_is_rejected_not_rewritten(canonical, bad_lookup):
    with pytest.raises(ValidationError):
        TaxonomyConcept(concept_id="id", taxonomy_version="t1", entity_type="TECHNICAL_SKILL", canonical=canonical,
                        normalized_canonical=bad_lookup, provenance={}, review={})

from datetime import datetime, timezone

import pytest
from beanie import PydanticObjectId
from pydantic import ValidationError

from app.domain.candidate import CandidateProfile
from app.domain.evidence import Evidence
from app.domain.entity import CandidateMention
from app.models import DOCUMENT_MODELS
from app.models.application import Application, ApplicationSubmission, ProcessingStatus
from app.models.candidate import Candidate, CVExtraction
from app.models.company import Company
from app.models.document import StoredDocument
from app.models.job import Job, JobStatus, JobVersion, JobVersionStatus
from app.models.language_conversion import LanguageConversionTable
from app.models.matching_result import MatchingResult
from app.models.scoring_config import ScoringConfig
from app.models.taxonomy import TaxonomyConcept, TaxonomyVersion
from app.models.user import User


pytestmark = pytest.mark.usefixtures("offline_documents")
OID = PydanticObjectId("0123456789abcdef01234567")


def samples():
    return [
        User(name="Recruiter", email="user@example.test", password_hash="test-hash", role="RECRUITER", company_id=OID, account_status="PENDING"),
        Company(name="Company"),
        StoredDocument(document_type="CV", original_filename="cv.pdf", storage_path="local/cv.pdf", file_hash="hash"),
        Job(company_id=OID, title="Engineer", public_slug="engineer", created_by=OID),
        JobVersion(job_id=OID, version_number=1, source_type="TEXT", raw_jd_text="Python", taxonomy_version="t1", extractor_version="jd1"),
        Candidate(full_name="Name", email=" A.B+cv@Example.test ", phone="123", address="HN"),
        CVExtraction(candidate_id=OID, document_id=OID, taxonomy_version="t1", extractor_version="cv1"),
        Application(job_id=OID, candidate_id=OID),
        ApplicationSubmission(application_id=OID, version_number=1, job_version_id=OID, cv_document_id=OID,
                              submitted_profile=CandidateProfile(full_name="Name", email="a@example.test", phone="123", address="HN")),
        MatchingResult(application_id=OID, submission_id=OID, job_version_id=OID, cv_extraction_id=OID,
                       required_score=.7, preferred_score=.5, final_score=65,
                       taxonomy_version="t1", language_conversion_version="l1", jd_extractor_version="jd1", cv_extractor_version="cv1",
                       matcher_version="m1", active_scoring_config_version=1, jd_text_hash="jd-hash", cv_text_hash="cv-hash"),
        ScoringConfig(job_id=OID, version=1, created_by=OID),
        TaxonomyVersion(version="t1", status="PUBLISHED", fingerprint="hash", concept_count=0),
        TaxonomyConcept(concept_id="python", taxonomy_version="t1", entity_type="TECHNICAL_SKILL", canonical="Python",
                        normalized_canonical="python", provenance={"sources": ["curated"]}, review={"reviewed": True, "decision": "ACCEPTED"}),
        LanguageConversionTable(version="l1", source="test-only-empty-table", mappings=[]),
    ]


def test_all_14_models_construct_and_json_round_trip():
    records = samples()
    assert {type(record) for record in records} == set(DOCUMENT_MODELS)
    for record in records:
        restored = type(record).model_validate_json(record.model_dump_json(by_alias=True))
        assert restored == record
        assert record.created_at.utcoffset().total_seconds() == 0
        assert record.id is None


def test_defaults_and_soft_delete_fields():
    job = Job(company_id=OID, title="Engineer", public_slug="slug", created_by=OID)
    assert job.status == JobStatus.OPEN
    assert job.active_version_id is None and job.deleted_at is None and job.deleted_by is None
    assert job.updated_at.tzinfo is not None
    assert samples()[4].status == JobVersionStatus.DRAFT
    assert samples()[8].processing_status == ProcessingStatus.SUBMITTED
    assert samples()[10].is_active is False
    for model in (User, Company, Candidate, Application):
        assert "deleted_at" in model.model_fields
    assert "deleted_at" in JobVersion.model_fields
    assert samples()[4].deleted_at is None


def test_candidate_identity_is_not_cv_and_keeps_gmail_characters():
    candidate = Candidate(full_name="Name", email="  A.B+CV@Gmail.com ", phone="123", address="HN")
    assert candidate.normalized_email == "a.b+cv@gmail.com"
    assert not {"employments", "projects", "skills", "educations"}.intersection(Candidate.model_fields)
    with pytest.raises(ValidationError):
        Candidate(full_name="Name", email="a@example.test", normalized_email="wrong", phone="1", address="HN")


def test_cv_extraction_reuses_domain_mentions_and_assertions():
    evidence = Evidence(document_id=str(OID), text="Python", start=0, end=6)
    mention = CandidateMention(id="m1", entity_type="TECHNICAL_SKILL", surface="Python", normalization_method="EXACT",
                               assertion="LEARNING", evidence=evidence)
    extraction = CVExtraction(candidate_id=OID, document_id=OID, taxonomy_version="t1", extractor_version="v1", mentions=[mention])
    restored = CVExtraction.model_validate_json(extraction.model_dump_json())
    assert isinstance(restored.mentions[0], CandidateMention)
    assert restored.mentions[0].assertion.value == "LEARNING"
    assert restored.mentions[0].evidence == evidence


@pytest.mark.parametrize("changes", [
    {"source_type": "TEXT", "raw_jd_text": None},
    {"source_type": "TEXT", "raw_jd_text": " "},
    {"source_type": "FILE", "raw_jd_text": None, "source_document_id": None},
    {"source_type": "FILE", "raw_jd_text": "pasted", "source_document_id": OID},
    {"version_number": 0}, {"version_number": True},
])
def test_job_version_invalid_source_or_version(changes):
    data = {"job_id": OID, "version_number": 1, "source_type": "TEXT", "raw_jd_text": "Python", "taxonomy_version": "t1", "extractor_version": "v1"}
    with pytest.raises(ValidationError):
        JobVersion.model_validate(data | changes)


def test_text_document_reference_is_not_a_second_uploaded_source():
    version = JobVersion(job_id=OID, version_number=1, source_type="TEXT", raw_jd_text="Python", source_document_id=OID,
                         taxonomy_version="t1", extractor_version="jd1")
    assert version.source_document_id == OID
    file_version = JobVersion(job_id=OID, version_number=2, source_type="FILE", source_document_id=OID,
                              taxonomy_version="t1", extractor_version="jd1")
    assert file_version.raw_jd_text is None


def test_unparsed_document_and_validated_parsed_document():
    assert StoredDocument(document_type="CV").canonical_text is None
    record = StoredDocument(document_type="JD", canonical_text="Python", parsing_method="TEXT", parser_version="p1")
    assert record.canonical_text == "Python"
    with pytest.raises(ValidationError):
        StoredDocument(document_type="JD", canonical_text="Python")
    with pytest.raises(ValidationError):
        StoredDocument(document_type="JD", canonical_text="Python", parsing_method="TEXT", parser_version="p1",
                       blocks=[{"id": "b", "text": "Django", "start": 0, "end": 6}])


def test_scoring_config_uses_phase1_validation():
    config = ScoringConfig(job_id=OID, version=1, created_by=OID)
    assert config.evidence_weights.stated_technical == .85
    assert config.special_rules.strict_gt_boundary_score == .95
    with pytest.raises(ValidationError):
        ScoringConfig(job_id=OID, version=2, created_by=OID, category_weights={"technical": .9})


def test_recruiter_requires_company_and_defaults_to_pending():
    with pytest.raises(ValidationError):
        User(name="Name", email="a@example.test", password_hash="hash", role="RECRUITER")
    user = User(name="Name", email="a@example.test", password_hash="hash", role="RECRUITER", company_id=OID)
    assert user.account_status.value == "PENDING"


def test_timezone_and_unknown_fields():
    with pytest.raises(ValidationError):
        Company(name="Name", created_at=datetime(2026, 1, 1))
    with pytest.raises(ValidationError):
        Company(name="Name", arbitrary="unexpected")
    assert Company(name="Name", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc)).created_at.year == 2026

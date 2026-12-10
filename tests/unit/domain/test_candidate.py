import pytest
from pydantic import ValidationError

from app.domain.candidate import (
    CandidateProfile, CertificationFact, CertificationStatus, CVExtractionResult,
    EducationFact, EmploymentFact, EmploymentType, ExtractedProfile, LanguageFact, ProjectFact,
)
from app.domain.common import CandidateAssertion, DateValue
from app.domain.entity import CandidateMention, EntityType, NormalizationMethod


@pytest.mark.parametrize("assertion", list(CandidateAssertion))
def test_assertion_survives_semantic_normalization_and_round_trip(evidence, assertion):
    mention = CandidateMention(
        id="skill", entity_type="TECHNICAL_SKILL", surface="Python",
        concept_id="python", canonical_name="Python", normalization_method="SEMANTIC",
        normalization_score=.9, evidence=evidence, assertion=assertion,
    )
    restored = CandidateMention.model_validate_json(mention.model_dump_json())
    assert restored.assertion == assertion
    assert restored.normalization_method == NormalizationMethod.SEMANTIC
    assert restored.surface == "Python"


def test_unknown_mention_can_remain_unresolved(evidence):
    mention = CandidateMention(id="m", entity_type=EntityType.CAPABILITY, surface="Python",
                               normalization_method="UNRESOLVED", evidence=evidence, assertion="STATED")
    assert mention.concept_id is None
    assert mention.canonical_name is None


def test_form_contact_is_separate_from_extraction():
    submitted = CandidateProfile(full_name="Candidate", email="  A.B+CV@Gmail.COM ", phone="123", address="HN")
    extracted = ExtractedProfile(email="different@example.com")
    assert submitted.normalized_email == "a.b+cv@gmail.com"
    assert submitted.email == "  A.B+CV@Gmail.COM "
    assert extracted.email != submitted.email


def test_pilot_fact_shapes_and_round_trip(evidence):
    start = DateValue(raw="2022", year=2022, precision="YEAR")
    end = DateValue(raw="2024", year=2024, precision="YEAR")
    skill = CandidateMention(id="python", entity_type="TECHNICAL_SKILL", surface="Python",
                             normalization_method="EXACT", concept_id="python", evidence=evidence, assertion="USED")
    result = CVExtractionResult(
        document_id="doc-1", taxonomy_version="taxonomy-2", extractor_version="cv-2",
        mentions=[skill],
        employments=[
            EmploymentFact(id="intern", employment_type="INTERNSHIP", start_date=start, end_date=end,
                           skill_mention_ids=["python"], evidence=[evidence]),
            EmploymentFact(id="freelance", employment_type="FREELANCE", evidence=[evidence]),
            EmploymentFact(id="ba", employment_type="FULL_TIME", role_mention_id="ba-role", evidence=[evidence]),
            EmploymentFact(id="bank", employment_type="CONTRACT", industry_mention_id="banking", evidence=[evidence]),
        ],
        projects=[ProjectFact(id="project", start_date=start, end_date=end, skill_mention_ids=["python"], evidence=[evidence])],
        educations=[EducationFact(id="edu", school="School", degree_mention_id="degree", major_mention_id="major",
                                 assertion="STUDYING", evidence=[evidence])],
        certifications=[CertificationFact(id="cert", certification_mention_id="istqb", status="PREPARING", evidence=[evidence])],
        languages=[LanguageFact(id="lang", language_mention_id="english", certificate_mention_id="toeic",
                                score=800, assertion="OBTAINED", evidence=[evidence])],
    )
    restored = CVExtractionResult.model_validate_json(result.model_dump_json())
    assert restored == result
    assert restored.employments[0].employment_type == EmploymentType.INTERNSHIP
    assert restored.employments[1].start_date is None
    assert restored.employments[2].industry_mention_id is None
    assert restored.employments[3].role_mention_id is None
    assert restored.projects[0].skill_mention_ids == ["python"]
    assert restored.certifications[0].status == CertificationStatus.PREPARING
    assert restored.languages[0].score == 800
    assert restored.employments[0].start_date.month is None


def test_employment_does_not_store_jd_specific_relevant_years(evidence):
    with pytest.raises(ValidationError):
        EmploymentFact(id="job", employment_type="FULL_TIME", evidence=[evidence], relevant_years=3)


def test_missing_evidence_and_invalid_certificate_status(evidence):
    with pytest.raises(ValidationError):
        EmploymentFact(id="job", employment_type="UNKNOWN", evidence=[])
    with pytest.raises(ValidationError):
        CertificationFact(id="cert", certification_mention_id="istqb", status="USED", evidence=[evidence])


def test_nested_evidence_validates_source_context(evidence):
    result = CVExtractionResult(document_id="doc-1", taxonomy_version="v1", extractor_version="v1",
                                projects=[ProjectFact(id="project", evidence=[evidence])])
    CVExtractionResult.model_validate(result.model_dump(), context={"canonical_texts": {"doc-1": "Python"}})
    with pytest.raises(ValidationError):
        CVExtractionResult.model_validate(result.model_dump(), context={"canonical_texts": {"doc-1": "Django"}})


def test_collection_defaults_are_independent():
    first = CVExtractionResult(document_id="a", taxonomy_version="v1", extractor_version="v1")
    second = CVExtractionResult(document_id="b", taxonomy_version="v1", extractor_version="v1")
    first.warnings.append("uncertain OCR")
    assert second.warnings == []

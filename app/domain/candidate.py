"""Candidate extraction data; dates and assertions are never inferred here."""

from enum import Enum
from typing import Annotated

from pydantic import Field

from .common import CandidateAssertion, DateValue, DomainModel, Identifier, ReviewItem
from .entity import CandidateMention
from .evidence import Evidence


class CandidateProfile(DomainModel):
    """Candidate-supplied contact data; extraction is stored separately."""

    full_name: str
    email: str
    phone: str
    address: str

    @property
    def normalized_email(self) -> str:
        return self.email.strip().lower()


class ExtractedProfile(DomainModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    date_of_birth: DateValue | None = None
    gender: str | None = None
    links: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


class EmploymentType(str, Enum):
    FULL_TIME = "FULL_TIME"
    PART_TIME = "PART_TIME"
    INTERNSHIP = "INTERNSHIP"
    FREELANCE = "FREELANCE"
    CONTRACT = "CONTRACT"
    UNKNOWN = "UNKNOWN"


class Fact(DomainModel):
    id: Identifier
    evidence: Annotated[list[Evidence], Field(min_length=1)]
    review_required: bool = False


class EmploymentFact(Fact):
    position_raw: str | None = None
    role_mention_id: str | None = None
    industry_mention_id: str | None = None
    company: str | None = None
    employment_type: EmploymentType
    start_date: DateValue | None = None
    end_date: DateValue | None = None
    skill_mention_ids: list[str] = Field(default_factory=list)
    responsibility_texts: list[str] = Field(default_factory=list)


class ProjectFact(Fact):
    name: str | None = None
    description: str | None = None
    start_date: DateValue | None = None
    end_date: DateValue | None = None
    skill_mention_ids: list[str] = Field(default_factory=list)


class EducationFact(Fact):
    school: str | None = None
    degree_mention_id: str | None = None
    major_mention_id: str | None = None
    start_date: DateValue | None = None
    end_date: DateValue | None = None
    assertion: CandidateAssertion


class CertificationStatus(str, Enum):
    OBTAINED = "OBTAINED"
    PREPARING = "PREPARING"
    UNKNOWN = "UNKNOWN"


class CertificationFact(Fact):
    certification_mention_id: str
    status: CertificationStatus
    score: float | None = None


class LanguageFact(Fact):
    language_mention_id: str
    proficiency_text: str | None = None
    certificate_mention_id: str | None = None
    score: float | None = None
    assertion: CandidateAssertion


class NarrativeEvidence(DomainModel):
    """A source statement with an owning fact, not an extracted skill/concept."""
    id: Identifier
    owner_id: Identifier
    assertion: CandidateAssertion
    evidence: Evidence


class CVExtractionResult(DomainModel):
    document_id: Identifier
    narrative_evidence: list[NarrativeEvidence] = Field(default_factory=list)
    profile: ExtractedProfile = Field(default_factory=ExtractedProfile)
    mentions: list[CandidateMention] = Field(default_factory=list)
    employments: list[EmploymentFact] = Field(default_factory=list)
    projects: list[ProjectFact] = Field(default_factory=list)
    educations: list[EducationFact] = Field(default_factory=list)
    certifications: list[CertificationFact] = Field(default_factory=list)
    languages: list[LanguageFact] = Field(default_factory=list)
    taxonomy_version: Identifier
    extractor_version: Identifier
    warnings: list[str] = Field(default_factory=list)
    review_items: list[ReviewItem] = Field(default_factory=list)

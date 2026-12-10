from typing import Annotated, Literal

from pydantic import HttpUrl, TypeAdapter, Field, SecretStr, StringConstraints, field_validator, model_validator

from app.domain.common import DomainModel, ReviewItem
from app.domain.entity import EntityMention
from app.domain.requirement import RequirementAtom, RequirementClause, RequirementExpression, RequirementImportance
from app.domain.scoring import ScoringConfig

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
EmailText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')]
NameText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
TitleText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ObjectIdText = Annotated[str, Field(pattern=r'^[0-9a-fA-F]{24}$')]


class RegisterRequest(DomainModel):
    company_code: Annotated[str, Field(pattern=r'^[0-9]{8}$')]
    name: NameText
    email: EmailText
    password: SecretStr

    @field_validator('password')
    @classmethod
    def nonempty_password(cls, value):
        if not 8 <= len(value.get_secret_value()) <= 1024:
            raise ValueError('New password must contain 8–1024 characters')
        return value


class LoginRequest(DomainModel):
    email: EmailText
    password: SecretStr

    @field_validator('password')
    @classmethod
    def existing_password_length(cls, value):
        if not 1 <= len(value.get_secret_value()) <= 1024:
            raise ValueError('Password must contain 1–1024 characters')
        return value


class ProfileUpdate(DomainModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')]
    current_password: SecretStr | None = None
    new_password: SecretStr | None = None

    @field_validator('current_password', 'new_password')
    @classmethod
    def valid_password_length(cls, value):
        if value is not None and not 1 <= len(value.get_secret_value()) <= 1024:
            raise ValueError('Password must contain 1–1024 characters')
        return value

    @field_validator('new_password')
    @classmethod
    def new_password_minimum(cls, value):
        if value is not None and len(value.get_secret_value()) < 8:
            raise ValueError('New password must contain 8–1024 characters')
        return value


class JobCreate(DomainModel):
    title: TitleText
    company_id: ObjectIdText | None = None  # Compatibility field; recruiter jobs are always scoped to actor.company_id.


class TextVersionCreate(DomainModel):
    raw_jd_text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100000)]
    taxonomy_version: NonBlank | None = None
    input_context: Literal['AUTO', 'REQUIREMENTS'] = 'AUTO'


class JDPreviewCreate(TextVersionCreate):
    title: TitleText | None = None


class InterpretationPatch(DomainModel):
    mentions: list[EntityMention]
    requirement_atoms: list[RequirementAtom]
    requirement_clauses: list[RequirementClause]
    requirement_tree: RequirementExpression | None = None
    review_items: list[ReviewItem]


class TaxonomyUpgrade(DomainModel):
    taxonomy_version: NonBlank | None = None


class ExpectedRevision(DomainModel):
    expected_revision: Annotated[int, Field(ge=0, strict=True)]


class RevisionInterpretationPatch(InterpretationPatch, ExpectedRevision):
    pass


class ReviewedPreviewCreate(JDPreviewCreate):
    interpretation: InterpretationPatch


class ScoringUpdate(DomainModel):
    config: ScoringConfig


class ImportanceUpdate(DomainModel):
    importance_overrides: dict[str, RequirementImportance]


class ApplyProfile(DomainModel):
    full_name: NameText
    email: EmailText
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class CompanyCreate(DomainModel):
    name: TitleText


class RejectionRequest(DomainModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class MemberStatusRequest(DomainModel):
    status: Literal['APPROVED', 'REJECTED', 'DISABLED']


class ManagerTransferRequest(DomainModel):
    target_id: ObjectIdText
    expected_primary_id: ObjectIdText | None


class CVRetryRequest(DomainModel):
    expected_status: Literal['SUBMITTED', 'FAILED']


class JDRetryRequest(DomainModel):
    expected_status: Literal['DRAFT', 'EXTRACTION_FAILED']


class RecruitmentStatusUpdate(DomainModel):
    status: Literal['VIEWED', 'INTERVIEW', 'REJECTED']
    automatic: bool = False


class SubmissionTrackingRequest(DomainModel):
    token: Annotated[str, StringConstraints(min_length=32, max_length=128)]


class CompanyRegistrationRequest(DomainModel):
    tax_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    contact_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    contact_email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')]
    contact_phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=40)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ''

    website: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] | None = None
    industry: Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)] | None = None
    company_size: Literal['1-10', '11-50', '51-200', '201-500', '501-1000', '1000+'] | None = None
    contact_position: Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)] | None = None

    @field_validator('website', 'industry', 'company_size', 'contact_position', mode='before')
    @classmethod
    def optional_text(cls, value):
        return value.strip() or None if isinstance(value, str) else value

    @field_validator('website')
    @classmethod
    def valid_website(cls, value):
        if value is not None:
            url = TypeAdapter(HttpUrl).validate_python(value)
            if url.username or url.password:
                raise ValueError('Website must not contain credentials')
        return value


class CompanyReceiptRequest(DomainModel):
    receipt: Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{43}$')]



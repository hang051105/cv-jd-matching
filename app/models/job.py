from enum import Enum
from typing import Literal

from beanie import PydanticObjectId
from pydantic import AwareDatetime, Field, model_validator
from pymongo import ASCENDING, DESCENDING, IndexModel

from app.domain.common import ReviewItem
from app.domain.entity import EntityMention
from app.domain.requirement import RequirementAtom, RequirementClause, RequirementExpression

from .base import BaseDocument, SoftDeleteDocument, VersionNumber


class JobStatus(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class SourceType(str, Enum):
    TEXT = "TEXT"
    FILE = "FILE"


class JobVersionStatus(str, Enum):
    DRAFT = "DRAFT"
    EXTRACTING = "EXTRACTING"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    CONFIRMED = "CONFIRMED"
    PUBLISHED = "PUBLISHED"
    SUPERSEDED = "SUPERSEDED"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"


class Job(SoftDeleteDocument):
    company_id: PydanticObjectId
    title: str = Field(min_length=1)
    public_slug: str = Field(min_length=1)
    job_code: str | None = None
    active_version_id: PydanticObjectId | None = None
    # Authoritative single-document selection. Legacy jobs fall back to flags
    # until their first explicit activation; historical configs are retained.
    active_scoring_config_id: PydanticObjectId | None = None
    pending_publication_id: PydanticObjectId | None = None
    status: JobStatus = JobStatus.OPEN
    created_by: PydanticObjectId
    deleted_by: PydanticObjectId | None = None
    workflow_token: str | None = None
    ranking_ready: bool = False
    # Current derived result context; content version remains unchanged.
    results_taxonomy_version: str | None = None
    workflow_error: dict[str, str] | None = None

    class Settings(SoftDeleteDocument.Settings):
        name = "jobs"
        indexes = [
            IndexModel([("public_slug", ASCENDING)], unique=True, name="uq_job_slug"),
            IndexModel([("company_id", ASCENDING), ("deleted_at", ASCENDING), ("created_at", DESCENDING)], name="ix_company_jobs"),
        ]


class JobVersion(BaseDocument):
    input_context: Literal['AUTO', 'REQUIREMENTS'] = 'AUTO'
    content_revision: int = Field(default=0, ge=0, strict=True)
    deleted_at: AwareDatetime | None = None
    job_id: PydanticObjectId
    version_number: VersionNumber
    source_type: SourceType
    source_document_id: PydanticObjectId | None = None
    raw_jd_text: str | None = None
    mentions: list[EntityMention] = Field(default_factory=list)
    requirement_atoms: list[RequirementAtom] = Field(default_factory=list)
    requirement_clauses: list[RequirementClause] = Field(default_factory=list)
    requirement_tree: RequirementExpression | None = None
    review_items: list[ReviewItem] = Field(default_factory=list)
    taxonomy_version: str = Field(min_length=1)
    extractor_version: str = Field(min_length=1)
    status: JobVersionStatus = JobVersionStatus.DRAFT
    confirmed_by: PydanticObjectId | None = None
    confirmed_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def one_source(self) -> "JobVersion":
        # TEXT can reference its canonical StoredDocument once persisted.
        # raw_jd_text means pasted input, not text extracted from an uploaded file.
        if self.source_type == SourceType.TEXT:
            if self.raw_jd_text is None or not self.raw_jd_text.strip():
                raise ValueError("TEXT requires nonempty raw_jd_text")
        elif self.source_document_id is None or self.raw_jd_text is not None:
            raise ValueError("FILE requires source_document_id and no pasted raw_jd_text")
        return self

    class Settings(BaseDocument.Settings):
        name = "job_versions"
        indexes = [
            IndexModel([("job_id", ASCENDING), ("version_number", ASCENDING)], unique=True, name="uq_job_version"),
            IndexModel([("job_id", ASCENDING)], unique=True,
                partialFilterExpression={"status": "PUBLISHED"}, name="uq_published_job_version"),
        ]

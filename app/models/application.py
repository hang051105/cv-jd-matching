from enum import Enum
from typing import Literal

from beanie import PydanticObjectId
from pydantic import AwareDatetime, Field, JsonValue
from pymongo import ASCENDING, IndexModel

from app.domain.candidate import CandidateProfile
from app.domain.common import DomainModel

from .base import BaseDocument, SoftDeleteDocument, VersionNumber, utc_now


class ProcessingStatus(str, Enum):
    SUBMITTED = "SUBMITTED"
    PROCESSING = "PROCESSING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"
    NEEDS_RESUBMISSION = "NEEDS_RESUBMISSION"


class ProcessingError(DomainModel):
    stage: str
    code: str
    message: str
    diagnostics: list[str] = Field(default_factory=list)


class Application(SoftDeleteDocument):
    job_id: PydanticObjectId
    candidate_id: PydanticObjectId
    current_submission_id: PydanticObjectId | None = None
    result_error: ProcessingError | None = None
    update_token_hash: str | None = None
    recruitment_status: Literal['NEW', 'VIEWED', 'INTERVIEW', 'REJECTED'] = 'NEW'

    class Settings(SoftDeleteDocument.Settings):
        name = "applications"
        indexes = [
            IndexModel([("job_id", ASCENDING), ("candidate_id", ASCENDING)], unique=True, name="uq_job_candidate"),
            IndexModel([("job_id", ASCENDING), ("deleted_at", ASCENDING)], name="ix_job_applications"),
        ]


class ApplicationSubmission(BaseDocument):
    receipt_code: str | None = None
    tracking_token_hash: str | None = None
    application_id: PydanticObjectId
    version_number: VersionNumber
    job_version_id: PydanticObjectId
    cv_document_id: PydanticObjectId
    cv_extraction_id: PydanticObjectId | None = None
    submitted_profile: CandidateProfile
    processing_status: ProcessingStatus = ProcessingStatus.SUBMITTED
    processing_error: ProcessingError | None = None
    submitted_at: AwareDatetime = Field(default_factory=utc_now)
    finalization_pending: bool = False
    processed_at: AwareDatetime | None = None
    processing_config_version: VersionNumber | None = None
    processing_config_snapshot: dict[str, JsonValue] | None = None

    class Settings(BaseDocument.Settings):
        name = "application_submissions"
        indexes = [
            IndexModel([("application_id", ASCENDING), ("version_number", ASCENDING)], unique=True, name="uq_submission_version"),
            IndexModel([("processing_status", ASCENDING), ("submitted_at", ASCENDING)], name="ix_submission_processing"),
            IndexModel([("tracking_token_hash", ASCENDING)], unique=True,
                partialFilterExpression={"tracking_token_hash": {"$type": "string"}}, name="uq_submission_tracking"),
        ]

from beanie import PydanticObjectId
from pydantic import Field, model_validator
from pymongo import ASCENDING, IndexModel

from app.domain.candidate import CVExtractionResult

from .base import BaseDocument, SoftDeleteDocument


class Candidate(SoftDeleteDocument):
    full_name: str
    email: str = Field(min_length=1)
    normalized_email: str = ""
    phone: str
    address: str
    # ISO timestamp preserves submission microseconds; BSON datetime truncates
    # to milliseconds and could let an older cross-job form overwrite a newer one.
    profile_submitted_at: str | None = None

    @model_validator(mode="after")
    def email_identity(self) -> "Candidate":
        normalized = self.email.strip().lower()
        if not normalized:
            raise ValueError("Candidate email must not be blank")
        if self.normalized_email and self.normalized_email != normalized:
            raise ValueError("normalized_email must equal email.strip().lower()")
        self.normalized_email = normalized
        return self

    class Settings(SoftDeleteDocument.Settings):
        name = "candidates"
        indexes = [IndexModel([("normalized_email", ASCENDING)], unique=True, name="uq_candidate_email")]


class CVExtraction(BaseDocument, CVExtractionResult):
    candidate_id: PydanticObjectId
    document_id: PydanticObjectId

    class Settings(BaseDocument.Settings):
        name = "cv_extractions"
        indexes = [
            IndexModel([("candidate_id", ASCENDING), ("document_id", ASCENDING)], name="ix_candidate_extractions"),
        ]

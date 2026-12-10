from beanie import PydanticObjectId
from pydantic import Field
from pymongo import ASCENDING, IndexModel

from app.domain.scoring import ScoringConfig as DomainScoringConfig
from app.domain.requirement import RequirementImportance

from .base import BaseDocument, VersionNumber


class ScoringConfig(BaseDocument, DomainScoringConfig):
    job_id: PydanticObjectId
    version: VersionNumber
    created_by: PydanticObjectId
    is_active: bool = False
    importance_overrides: dict[str, RequirementImportance] = Field(default_factory=dict)

    class Settings(BaseDocument.Settings):
        name = "scoring_configs"
        indexes = [
            IndexModel([("job_id", ASCENDING), ("version", ASCENDING)], unique=True, name="uq_scoring_version"),
            IndexModel([("job_id", ASCENDING)], unique=True,
                       partialFilterExpression={"is_active": True}, name="uq_active_scoring_config"),
        ]

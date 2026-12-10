

from datetime import datetime, timezone
from typing import Annotated

from beanie import Document, PydanticObjectId
from pydantic import AwareDatetime, ConfigDict, Field


VersionNumber = Annotated[int, Field(strict=True, ge=1)]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class BaseDocument(Document):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, validate_default=True,
        populate_by_name=True,
    )
    created_at: AwareDatetime = Field(default_factory=utc_now)

    class Settings:
        validate_on_save = True
        keep_nulls = True


class MutableDocument(BaseDocument):
    updated_at: AwareDatetime = Field(default_factory=utc_now)


class SoftDeleteDocument(MutableDocument):
    deleted_at: AwareDatetime | None = None


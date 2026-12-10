from enum import Enum

from beanie import PydanticObjectId
from pydantic import Field, model_validator
from pymongo import ASCENDING, IndexModel

from .base import SoftDeleteDocument


class UserRole(str, Enum):
    ADMIN = "ADMIN"
    RECRUITER = "RECRUITER"


class AccountStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    DISABLED = "DISABLED"
    REJECTED = "REJECTED"


class User(SoftDeleteDocument):
    company_id: PydanticObjectId | None = None
    name: str
    email: str = Field(min_length=1)
    password_hash: str = Field(repr=False, min_length=1)
    role: UserRole
    account_status: AccountStatus = AccountStatus.PENDING
    token_version: int = Field(default=0, ge=0, strict=True)
    must_change_password: bool = False
    status_changed_by: PydanticObjectId | None = None

    @model_validator(mode="after")
    def recruiter_company(self) -> "User":
        if self.role == UserRole.RECRUITER and self.company_id is None:
            raise ValueError("RECRUITER must belong to a company")
        return self

    class Settings(SoftDeleteDocument.Settings):
        name = "users"
        indexes = [
            IndexModel([("email", ASCENDING)], unique=True, name="uq_user_email"),
            IndexModel([("company_id", ASCENDING), ("deleted_at", ASCENDING)], name="ix_user_company"),
        ]

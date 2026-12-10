from typing import Literal

from pydantic import Field, model_validator
from beanie import PydanticObjectId
from pydantic import AwareDatetime
from pymongo import IndexModel, ASCENDING

from .base import SoftDeleteDocument


class Company(SoftDeleteDocument):
    name: str = Field(min_length=1)
    # ObjectId remains the internal identity for all existing relationships.
    company_code: str | None = Field(default=None, pattern=r'^[0-9]{8}$')
    registration_status: Literal['PENDING', 'APPROVED', 'REJECTED'] = 'APPROVED'
    primary_recruiter_id: PydanticObjectId | None = None
    provisioning_token: str | None = None
    management_token: str | None = None
    decision_by: PydanticObjectId | None = None
    decision_at: AwareDatetime | None = None
    rejection_reason: str | None = Field(default=None, max_length=1000)
    primary_changed_by: PydanticObjectId | None = None
    primary_changed_at: AwareDatetime | None = None
    tax_number: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=500)
    website: str | None = Field(default=None, max_length=2048)
    industry: str | None = Field(default=None, max_length=150)
    company_size: Literal["1-10", "11-50", "51-200", "201-500", "501-1000", "1000+"] | None = None
    contact_position: str | None = Field(default=None, max_length=150)
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    registration_note: str | None = None
    receipt_hash: str | None = None

    @model_validator(mode='after')
    def pending_has_no_code(self):
        if self.registration_status != 'APPROVED' and self.company_code is not None:
            raise ValueError('Pending companies cannot have a registration code')
        return self

    class Settings(SoftDeleteDocument.Settings):
        name = "companies"
        indexes = [IndexModel([('company_code', ASCENDING)], unique=True,
            partialFilterExpression={'company_code': {'$type': 'string'}}, name='uq_company_code'),
            IndexModel([('tax_number', ASCENDING)], unique=True, name='uq_active_company_tax',
                partialFilterExpression={'tax_number': {'$type': 'string'}, 'deleted_at': None,
                    'registration_status': {'$in': ['PENDING', 'APPROVED']}})]


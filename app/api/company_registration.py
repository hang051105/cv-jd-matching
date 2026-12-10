from fastapi import APIRouter, Depends

from app.core.dependencies import services
from app.schemas.workflow import CompanyRegistrationRequest, CompanyReceiptRequest

router = APIRouter(prefix='/public/company-registrations', tags=['public'])


@router.post('', status_code=201)
async def submit(payload: CompanyRegistrationRequest, container=Depends(services)):
    return await container.company_registration.submit(payload)


@router.post('/status')
async def status(payload: CompanyReceiptRequest, container=Depends(services)):
    # Receipt is sent in the body, never exposed in access-log query strings.
    return await container.company_registration.status(payload.receipt)

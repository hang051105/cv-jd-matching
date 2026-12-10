from typing import Literal

from fastapi import APIRouter, Depends, Query, Response

from app.core.dependencies import actor, services
from app.schemas.workflow import CompanyCreate, ObjectIdText, RejectionRequest
from .responses import view

router = APIRouter(prefix='/admin', tags=['admin'])


@router.get('/dashboard')
async def dashboard(who=Depends(actor), container=Depends(services)):
    return await container.admin.dashboard(who)


@router.get('/pending-approvals')
async def pending_approvals(who=Depends(actor), container=Depends(services)):
    return await container.admin.pending_approvals(who)


@router.get('/{resource}')
async def listing(resource: Literal['recruiters', 'companies', 'jobs', 'candidates', 'applications', 'taxonomy'],
                   offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500),
                   who=Depends(actor), container=Depends(services)):
    return await container.admin.listing(who, resource, offset=offset, limit=limit)


@router.post('/companies', status_code=201)
async def create_company(payload: CompanyCreate, who=Depends(actor), container=Depends(services)):
    return view(await container.admin.create_company(who, payload), exclude={'receipt_hash'})


@router.post('/companies/{company_id}/approve')
async def approve_company(company_id: ObjectIdText, response: Response, who=Depends(actor), container=Depends(services)):
    response.headers['Cache-Control'] = 'no-store'
    company, credentials = await container.company_registration.approve(who, company_id)
    return view(company, exclude={'receipt_hash'}) | {'initial_credentials': credentials}


@router.post('/companies/{company_id}/reject')
async def reject_company(company_id: ObjectIdText, payload: RejectionRequest, who=Depends(actor), container=Depends(services)):
    return view(await container.company_registration.reject(who, company_id, payload.reason), exclude={'receipt_hash'})


@router.post('/recruiters/{user_id}/approve')
async def approve(user_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    return view(await container.admin.recruiter_status(who, user_id, 'APPROVED'), exclude={'password_hash'})


@router.post('/recruiters/{user_id}/disable')
async def disable(user_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    return view(await container.admin.recruiter_status(who, user_id, 'DISABLED'), exclude={'password_hash'})

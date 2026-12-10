from fastapi import APIRouter, Depends, Query

from app.core.dependencies import actor, services
from app.schemas.workflow import ObjectIdText, MemberStatusRequest, ManagerTransferRequest

router = APIRouter(prefix='/companies', tags=['company members'])


@router.get('/{company_id}')
async def company(company_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    row = await container.members.company(who, company_id)
    return {'id': str(row.id), 'name': row.name,
        'primary_recruiter_id': str(row.primary_recruiter_id) if row.primary_recruiter_id else None}


@router.get('/{company_id}/members')
async def members(company_id: ObjectIdText, search: str = Query('', max_length=254),
        offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
        who=Depends(actor), container=Depends(services)):
    return await container.members.listing(who, company_id, search=search, offset=offset, limit=limit)


@router.patch('/{company_id}/members/{user_id}/status')
async def status(company_id: ObjectIdText, user_id: ObjectIdText, payload: MemberStatusRequest,
        who=Depends(actor), container=Depends(services)):
    return await container.members.status(who, company_id, user_id, payload.status)


@router.post('/{company_id}/transfer-manager')
async def transfer(company_id: ObjectIdText, payload: ManagerTransferRequest,
        who=Depends(actor), container=Depends(services)):
    return await container.members.transfer(who, company_id, payload.target_id, payload.expected_primary_id)

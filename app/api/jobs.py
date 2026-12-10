from fastapi import APIRouter, Depends, Query

from app.core.dependencies import services, actor
from app.schemas.workflow import JobCreate, ObjectIdText
from .responses import view
from app.models.user import User

router = APIRouter(prefix='/jobs', tags=['jobs'])


@router.post('', status_code=201)
async def create_job(payload: JobCreate, who=Depends(actor), container=Depends(services)):
    return view(await container.jobs.create(who, payload))


@router.get('')
async def list_jobs(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500),
                    who=Depends(actor), container=Depends(services)):
    rows = []
    for job in await container.jobs.listing(who, offset=offset, limit=limit):
        creator = await container.jobs.repo.get(User, job.created_by)
        rows.append(view(job) | {'created_by_name': creator.name if creator else None})
    return rows


@router.get('/{job_id}')
async def get_job(job_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    return view(await container.jobs.job(who, job_id))


@router.post('/{job_id}/close')
async def close_job(job_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    return view(await container.jobs.close(who, job_id))


@router.delete('/{job_id}')
async def delete_job(job_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    await container.jobs.delete(who, job_id)
    return {'deleted': True}

from app.services.processing.queue import dispatch
from pathlib import Path

from fastapi import APIRouter, Depends, Query, BackgroundTasks
from fastapi.responses import FileResponse

from app.core.dependencies import actor, services
from app.schemas.workflow import ObjectIdText, RecruitmentStatusUpdate, CVRetryRequest

router = APIRouter(tags=['applications'])


@router.post('/submissions/{submission_id}/retry', status_code=202)
async def retry(submission_id: ObjectIdText, payload: CVRetryRequest, background: BackgroundTasks,
        who=Depends(actor), container=Depends(services)):
    sub = await container.recovery.retry_cv(who, submission_id, payload.expected_status)
    await dispatch(container, background, 'CV', sub.id, retry=True)
    return {'submission_id': str(sub.id), 'status': sub.processing_status}


@router.patch('/applications/{application_id}/recruitment-status')
async def recruitment_status(application_id: ObjectIdText, payload: RecruitmentStatusUpdate,
                             who=Depends(actor), container=Depends(services)):
    return await container.queries.set_recruitment_status(who, application_id, payload.status, automatic=payload.automatic)


@router.get('/applications')
async def list_applications(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500),
                            who=Depends(actor), container=Depends(services)):
    return await container.queries.listing(who, offset=offset, limit=limit)


@router.get('/jobs/{job_id}/ranking')
async def ranking(job_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    return await container.queries.ranking(who, job_id)


@router.get('/jobs/{job_id}/applications/{application_id}')
async def detail(job_id: ObjectIdText, application_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    return await container.queries.detail(who, job_id, application_id)


@router.get('/applications/{application_id}/cv')
async def original_cv(application_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    path, filename = await container.queries.cv(who, application_id)
    return FileResponse(path, media_type='application/pdf', filename=Path(filename or 'cv.pdf').name)


@router.get('/jobs/{job_id}/applications/{application_id}/matching-history')
async def matching_history(job_id: ObjectIdText, application_id: ObjectIdText,
        offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
        who=Depends(actor), container=Depends(services)):
    return await container.queries.history(who, job_id, application_id, offset, limit)


@router.post('/applications/{application_id}/update-code')
async def issue_update_code(application_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    from app.models.application import Application
    from app.models.job import Job
    from app.core.exceptions import require
    from app.services.workflow.access import authorize_job
    from app.services.workflow.coordination import job_guard
    from app.services.applications.capabilities import issue_update_code
    record = await container.queries.repo.get(Application, application_id)
    require(record is not None and record.deleted_at is None, 'NOT_FOUND', 'Application not found.', 404)
    authorize_job(who, await container.queries.repo.get(Job, record.job_id))
    async with job_guard(container.queries.repo, record.job_id):
        current = await container.queries.repo.get(Application, application_id)
        token, token_hash = issue_update_code()
        await container.queries.repo.transition(current, {'update_token_hash': current.update_token_hash},
            {'update_token_hash': token_hash})
    return {'update_token': token}

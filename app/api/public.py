from app.services.processing.queue import dispatch
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from starlette.datastructures import UploadFile
from .uploads import read_upload

from app.core.dependencies import services
from app.core.exceptions import require
from app.schemas.workflow import ApplyProfile, SubmissionTrackingRequest
from app.models.application import ApplicationSubmission
from app.services.applications.capabilities import digest, update_token_format

router = APIRouter(prefix='/public/jobs', tags=['public apply'])


@router.get('/{slug}')
async def public_job(slug: str, container=Depends(services)):
    return await container.public_jobs.get(slug)


@router.post('/{slug}/apply', status_code=202)
async def apply(slug: str, request: Request, background: BackgroundTasks, container=Depends(services)):
    async with request.form() as form:
        fields = {'full_name', 'email', 'phone', 'address'}
        require(fields | {'cv'} <= set(form.keys()) <= fields | {'cv', 'update_token'} and len(form.multi_items()) == len(form),
            'INVALID_APPLICATION', 'Contact form and a PDF CV are required.', 422)
        profile = ApplyProfile.model_validate({field: form[field] for field in fields})
        upload = form['cv']
        require(isinstance(upload, UploadFile), 'CV_REQUIRED', 'A PDF CV is required.', 422)
        credentials = {}
        token = form.get('update_token')
        require(token is None or update_token_format(token), 'INVALID_UPDATE_TOKEN', 'Invalid update token.', 422)
        sub = await container.apply.submit(slug, profile, await read_upload(upload), upload.filename,
            update_token=token, credentials=credentials)
    await dispatch(container, background, 'CV', sub.id)
    # No candidate identity lookup, score, internal path, or profile in public response.
    return {'status': 'SUBMITTED', 'receipt': sub.receipt_code or str(sub.id), **credentials}


tracking_router = APIRouter(prefix='/public/submissions', tags=['public tracking'])


@tracking_router.post('/status')
async def submission_status(payload: SubmissionTrackingRequest, container=Depends(services)):
    rows = await container.apply.repo.find(ApplicationSubmission,
        {'tracking_token_hash': digest(payload.token)}, limit=1)
    require(bool(rows), 'NOT_FOUND', 'Không tìm thấy mã theo dõi hồ sơ.', 404)
    sub = rows[0]
    status = 'PROCESSING' if sub.finalization_pending else sub.processing_status
    queue = getattr(container, 'queue', None)
    if queue is not None and status in ('SUBMITTED', 'PROCESSING'):
        task = await queue.collection.find_one({'_id': f'CV:{sub.id}'}, {'state': 1})
        if task and task['state'] in ('RECOVERY_REQUIRED', 'FAILED'):
            status = 'FAILED'
    return {'receipt': sub.receipt_code, 'status': status,
        'message': 'Hồ sơ đã được giữ lại nhưng chưa đọc đủ nội dung CV để đánh giá. Vui lòng nộp lại PDF có chữ rõ hoặc bản scan rõ nét bằng mã nộp lại CV.'
            if status=='NEEDS_RESUBMISSION' else 'Không thể xử lý CV. Vui lòng liên hệ nhà tuyển dụng hoặc nộp lại CV bằng mã riêng.'
            if status == 'FAILED' else None}

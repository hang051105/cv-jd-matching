from app.services.processing.queue import dispatch
from fastapi import APIRouter, Depends, BackgroundTasks, Request, Query
from json import JSONDecodeError
from pydantic import TypeAdapter
from starlette.datastructures import UploadFile
from .uploads import read_upload

from app.core.dependencies import services, actor
from app.core.exceptions import require
from app.schemas.workflow import TextVersionCreate, InterpretationPatch, TaxonomyUpgrade, ObjectIdText, ReviewedPreviewCreate, JDPreviewCreate, ExpectedRevision, RevisionInterpretationPatch, TitleText
from .responses import view
from app.schemas.workflow import JDRetryRequest

router = APIRouter(prefix='/jobs', tags=['job versions'])


@router.post('/{job_id}/versions/{version}/retry', status_code=202)
async def retry(job_id: ObjectIdText, version: int, payload: JDRetryRequest, background: BackgroundTasks,
        who=Depends(actor), container=Depends(services)):
    row = await container.recovery.retry_jd(who, job_id, version, payload.expected_status)
    await dispatch(container, background, 'JD', row.id, retry=True)
    return view(row)


@router.get('/taxonomy/{taxonomy_version}/concepts')
async def search_concepts(taxonomy_version: str, q: str = Query('', max_length=200),
        category: str = 'technical', entity_type: str | None = None,
        who=Depends(actor), container=Depends(services)):
    return await container.jobs.search_concepts(who, taxonomy_version, q, category, entity_type)


@router.post('/{job_id}/reviewed-preview', status_code=201)
async def save_preview(job_id: ObjectIdText, request: Request, who=Depends(actor), container=Depends(services)):
    if request.headers.get('content-type', '').split(';')[0] == 'application/json':
        payload = ReviewedPreviewCreate.model_validate(await request.json())
        result = await container.jobs.save_preview(who, job_id, payload.taxonomy_version,
            payload.interpretation, raw_text=payload.raw_jd_text, title=payload.title, input_context=payload.input_context)
    else:
        async with request.form() as form:
            require({'file', 'taxonomy_version', 'interpretation'} <= set(form.keys()) <= {'file', 'taxonomy_version', 'interpretation', 'title', 'input_context'} and len(form.multi_items()) == len(form),
                'INVALID_SOURCE', 'Expected source and edited interpretation.', 422)
            require(form.get('title') is None or isinstance(form.get('title'), str) and bool(form.get('title').strip()), 'INVALID_SOURCE', 'Nonblank title expected.', 422)
            title = TypeAdapter(TitleText).validate_python(form['title']) if form.get('title') is not None else None
            upload, taxonomy = form['file'], form['taxonomy_version']
            require(isinstance(upload, UploadFile) and isinstance(taxonomy, str) and bool(taxonomy.strip()),
                'INVALID_SOURCE', 'Invalid preview source.', 422)
            edited = InterpretationPatch.model_validate_json(form['interpretation'])
            result = await container.jobs.save_preview(who, job_id, taxonomy, edited,
                content=await read_upload(upload), filename=upload.filename, title=title, input_context=TypeAdapter(TextVersionCreate.model_fields["input_context"].annotation).validate_python(form.get("input_context", "AUTO")))
    return view(result)


@router.post('/preview')
async def preview(request: Request, who=Depends(actor), container=Depends(services)):
    if request.headers.get('content-type', '').split(';')[0] == 'application/json':
        try:
            payload = JDPreviewCreate.model_validate(await request.json())
        except JSONDecodeError:
            require(False, 'INVALID_SOURCE', 'Invalid JSON input.', 422)
        return await container.jobs.preview(who, payload.taxonomy_version, raw_text=payload.raw_jd_text, title=payload.title, input_context=payload.input_context)
    async with request.form() as form:
        require(set(form.keys()) <= {'file', 'taxonomy_version', 'title', 'input_context'} and len(form.multi_items()) == len(form),
            'INVALID_SOURCE', 'Choose one JD source.', 422)
        require(form.get('title') is None or isinstance(form.get('title'), str) and bool(form.get('title').strip()), 'INVALID_SOURCE', 'Nonblank title expected.', 422)
        title = TypeAdapter(TitleText).validate_python(form['title']) if form.get('title') is not None else None
        upload, taxonomy = form.get('file'), form.get('taxonomy_version')
        require(isinstance(upload, UploadFile) and (taxonomy is None or isinstance(taxonomy, str) and bool(taxonomy.strip())),
            'INVALID_SOURCE', 'JD file and optional nonblank taxonomy_version expected.', 422)
        return await container.jobs.preview(who, taxonomy, content=await read_upload(upload), filename=upload.filename, title=title, input_context=TypeAdapter(TextVersionCreate.model_fields["input_context"].annotation).validate_python(form.get("input_context", "AUTO")))


@router.get('/{job_id}/versions')
async def list_versions(job_id: ObjectIdText, offset: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=500),
                        who=Depends(actor), container=Depends(services)):
    return await container.jobs.versions(who, job_id, offset=offset, limit=limit)


@router.post('/{job_id}/versions', status_code=202)
async def create_version(job_id: ObjectIdText, request: Request, background: BackgroundTasks,
                         who=Depends(actor), container=Depends(services)):
    if request.headers.get('content-type', '').split(';')[0] == 'application/json':
        try:
            payload = TextVersionCreate.model_validate(await request.json())
        except JSONDecodeError:
            require(False, 'INVALID_SOURCE', 'Invalid JSON input.', 422)
        version = await container.jobs.create_version(who, job_id, payload.taxonomy_version, raw_text=payload.raw_jd_text, input_context=payload.input_context)
    else:
        async with request.form() as form:
            require(set(form.keys()) <= {'file', 'taxonomy_version', 'input_context'}, 'INVALID_SOURCE', 'Choose one JD source.', 422)
            upload, taxonomy = form.get('file'), form.get('taxonomy_version')
            require(isinstance(upload, UploadFile) and (taxonomy is None or isinstance(taxonomy, str) and bool(taxonomy.strip())),
                'INVALID_SOURCE', 'JD file and optional nonblank taxonomy_version expected.', 422)
            version = await container.jobs.create_version(who, job_id, taxonomy,
                content=await read_upload(upload), filename=upload.filename, input_context=TypeAdapter(TextVersionCreate.model_fields["input_context"].annotation).validate_python(form.get("input_context", "AUTO")))
    await dispatch(container, background, 'JD', version.id)
    return view(version)


@router.get('/{job_id}/versions/{version}')
async def get_version(job_id: ObjectIdText, version: int, who=Depends(actor), container=Depends(services)):
    _, result = await container.jobs.version(who, job_id, version)
    return view(result)


@router.delete('/{job_id}/versions/{version}')
async def delete_version(job_id: ObjectIdText, version: int, who=Depends(actor), container=Depends(services)):
    return view(await container.jobs.delete_version(who, job_id, version))


@router.patch('/{job_id}/versions/{version}/requirements')
async def patch_requirements(job_id: ObjectIdText, version: int, payload: RevisionInterpretationPatch,
                             who=Depends(actor), container=Depends(services)):
    interpretation = InterpretationPatch.model_validate(payload.model_dump(exclude={'expected_revision'}))
    return view(await container.jobs.patch(who, job_id, version, interpretation, expected_revision=payload.expected_revision))


@router.post('/{job_id}/versions/{version}/confirm')
async def confirm(job_id: ObjectIdText, version: int, payload: ExpectedRevision, who=Depends(actor), container=Depends(services)):
    return view(await container.jobs.confirm(who, job_id, version, expected_revision=payload.expected_revision))


@router.post('/{job_id}/versions/{version}/publish')
async def publish(job_id: ObjectIdText, version: int, background: BackgroundTasks,
                  who=Depends(actor), container=Depends(services)):
    published = await container.jobs.publish(who, job_id, version)
    await dispatch(container, background, 'REMATCH', published.job_id, published.id)
    return view(published)


@router.post('/{job_id}/taxonomy-upgrade', status_code=202)
async def taxonomy_upgrade(job_id: ObjectIdText, payload: TaxonomyUpgrade, background: BackgroundTasks,
                           who=Depends(actor), container=Depends(services)):
    return await container.processor.recompute_taxonomy(who, job_id, payload.taxonomy_version)


@router.get('/{job_id}/taxonomy-status')
async def taxonomy_status(job_id: ObjectIdText, who=Depends(actor), container=Depends(services)):
    return await container.processor.taxonomy_status(who, job_id)

"""HTTP composition, injectable for offline tests. Runtime wiring is separate."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.core.exceptions import WorkflowError
from app.services.document_parser.exceptions import DocumentParserError
from . import auth, jobs, job_versions, applications, admin, public, scoring, taxonomy_admin, company_registration
from . import members


def create_http_app(container=None, *, lifespan=None):
    @asynccontextmanager
    async def injected_lifespan(app):
        if container is None:
            raise RuntimeError('Explicit workflow container/lifespan is required; runtime policies are not inferred.')
        yield

    app = FastAPI(title='CV–JD Matching System', lifespan=lifespan or injected_lifespan)
    app.state.services = container
    from .body_limit import BodySizeLimitMiddleware
    app.add_middleware(BodySizeLimitMiddleware)

    @app.middleware('http')
    async def request_budgets(request, call_next):
        length = request.headers.get('content-length')
        if length is not None:
            try:
                oversized = int(length) > 12 * 1024 * 1024
            except ValueError:
                oversized = True
            if oversized:
                return JSONResponse(status_code=413, content={'error': {'code': 'REQUEST_TOO_LARGE', 'message': 'Request exceeds 12 MiB.'}})
        runtime = app.state.services
        limits = getattr(runtime, 'limits', None)
        if limits is not None:
            try:
                rejection = await limits.check(request)
            except Exception:
                return JSONResponse(status_code=503, content={'error': {'code': 'LIMIT_SERVICE_UNAVAILABLE', 'message': 'Please retry later.'}})
            if rejection:
                status, code, message, delay = rejection
                return JSONResponse(status_code=status, headers={'Retry-After': str(delay)},
                    content={'error': {'code': code, 'message': message}})
        response = await call_next(request)
        if request.url.path.startswith('/public/submissions') or request.url.path.endswith('/apply') or request.url.path.endswith('/update-code'):
            response.headers['Cache-Control'] = 'no-store'
            response.headers['Referrer-Policy'] = 'no-referrer'
        return response

    @app.get('/health/ready', include_in_schema=False)
    async def readiness():
        runtime = app.state.services
        queue = getattr(runtime, 'queue', None)
        if queue is None or not queue.ready:
            return JSONResponse(status_code=503, content={'ready': False,
                'progress': queue.progress_snapshot() if queue and hasattr(queue, 'progress_snapshot') else None})
        try:
            await queue.db.command('ping')
        except Exception:
            return JSONResponse(status_code=503, content={'ready': False})
        return {'ready': True, 'progress': queue.progress_snapshot() if hasattr(queue, 'progress_snapshot') else None}

    @app.get('/health/semantic',include_in_schema=False)
    async def semantic_readiness():
        runtime=getattr(getattr(app.state.services,'jobs',None),'runtime',None)
        if runtime and hasattr(runtime, 'semantic_health'):
            return runtime.semantic_health()
        return getattr(runtime,'semantic_state',{'state':'NOT_CONFIGURED'})

    @app.exception_handler(WorkflowError)
    async def workflow_error(request, exc):
        return JSONResponse(status_code=exc.status_code, content={'error': {'code': exc.code, 'message': exc.message, 'issues': exc.issues}})

    async def invalid_request(request, exc):
        # Do not echo raw inputs, passwords or validation context containing secrets.
        return JSONResponse(status_code=422, content={'error': {'code': 'VALIDATION_ERROR', 'message': 'Invalid request.', 'issues': [{'path': list(e.get('loc', ())), 'type': e.get('type','invalid')} for e in exc.errors()]}})

    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(ValidationError, invalid_request)

    @app.exception_handler(DocumentParserError)
    async def invalid_document(request, exc):
        return JSONResponse(status_code=422, content={'error': {
            'code': exc.code, 'message': 'Document could not be read or exceeds application limits.'}})

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        return JSONResponse(status_code=500, content={'error': {'code': 'INTERNAL_ERROR', 'message': 'Request could not be completed.'}})

    for module in (auth, jobs, job_versions, applications, taxonomy_admin, admin, public, scoring, company_registration, members):
        app.include_router(module.router)
    app.include_router(public.tracking_router)
    return app

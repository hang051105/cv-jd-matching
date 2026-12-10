from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.core.dependencies import services, current_user
from app.core.exceptions import WorkflowError
from app.schemas.workflow import RegisterRequest, LoginRequest, ProfileUpdate
from app.services.auth.service import public_user

router = APIRouter(prefix='/auth', tags=['auth'])


@router.post('/register', status_code=201)
async def register(payload: RegisterRequest, container=Depends(services)):
    return await container.auth.register(payload)


@router.post('/login')
async def login(payload: LoginRequest, request: Request, container=Depends(services)):
    limits = getattr(container, 'limits', None)
    if limits is not None:
        try:
            rejection = await limits.check_account(request, payload.email)
        except Exception:
            return JSONResponse(status_code=503, content={'error': {'code': 'LIMIT_SERVICE_UNAVAILABLE', 'message': 'Please retry later.'}})
        if rejection:
            status, code, message, delay = rejection
            return JSONResponse(status_code=status, headers={'Retry-After': str(delay)},
                content={'error': {'code': code, 'message': message}})
    try:
        return await container.auth.login(payload)
    except WorkflowError as exc:
        if exc.code!='INVALID_CREDENTIALS' or limits is None or not hasattr(limits,'record_login_failure'):
            raise
        try:
            rejection=await limits.record_login_failure(payload.email)
        except Exception:
            return JSONResponse(status_code=503,content={'error':{'code':'LIMIT_SERVICE_UNAVAILABLE','message':'Please retry later.'}})
        if rejection:
            status,code,message,delay=rejection
            return JSONResponse(status_code=status,headers={'Retry-After':str(delay)},
                content={'error':{'code':code,'message':message}})
        raise


@router.get('/me')
async def me(user=Depends(current_user), container=Depends(services)):
    return await container.auth.user_view(user)


@router.patch('/me')
async def update_me(payload: ProfileUpdate, user=Depends(current_user), container=Depends(services)):
    return await container.auth.update_profile(user, payload)

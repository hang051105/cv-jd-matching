from fastapi import Depends, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.core.exceptions import require

bearer = HTTPBearer(auto_error=False)


def services(request: Request):
    return request.app.state.services


async def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
                       container=Depends(services)):
    require(credentials is not None and credentials.scheme.lower() == 'bearer',
        'UNAUTHENTICATED', 'Authentication required.', 401)
    return await container.auth.current_user(credentials.credentials)


def actor(user=Depends(current_user), container=Depends(services)):
    return container.auth.actor(user)

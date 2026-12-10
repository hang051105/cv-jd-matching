"""Bound JSON and multipart bodies even when Content-Length is absent."""
from fastapi.responses import JSONResponse


class BodySizeLimitMiddleware:
    def __init__(self, app, max_bytes=12 * 1024 * 1024):
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        chunks, total = [], 0
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                return
            body = message.get('body', b'')
            total += len(body)
            if total > self.max_bytes:
                response = JSONResponse(status_code=413, content={'error': {
                    'code': 'REQUEST_TOO_LARGE', 'message': 'Request exceeds 12 MiB.'}})
                return await response(scope, receive, send)
            chunks.append(body)
            if not message.get('more_body', False):
                break
        buffered = b''.join(chunks)
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {'type': 'http.request', 'body': buffered, 'more_body': False}

        return await self.app(scope, replay, send)

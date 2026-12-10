from types import SimpleNamespace

from fastapi.testclient import TestClient
from app.api.application import create_http_app


def test_chunked_request_is_rejected_before_parsing_or_login():
    called = False

    class Auth:
        async def login(self, payload):
            nonlocal called
            called = True
            return {}

    def chunks():
        for _ in range(13):
            yield b'x' * (1024 * 1024)

    with TestClient(create_http_app(SimpleNamespace(auth=Auth()))) as client:
        result = client.post('/auth/login', content=chunks(),
            headers={'Transfer-Encoding': 'chunked', 'Content-Type': 'application/json'})
    assert result.status_code == 413
    assert result.json()['error']['code'] == 'REQUEST_TOO_LARGE'
    assert not called

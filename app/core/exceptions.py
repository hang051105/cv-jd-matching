"""Safe application errors. Never expose an underlying traceback or secret."""


class WorkflowError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409, issues=None):
        self.code, self.message, self.status_code = code, message, status_code
        self.issues = issues or []
        super().__init__(message)


def require(condition, code, message, status_code=409, *, path=None):
    if not condition:
        raise WorkflowError(code, message, status_code, issues=[dict(path=path,type=code)] if path else [])

"""Diagnostic stack frames without document text, source lines or local values."""
from app.core.exceptions import WorkflowError
from app.services.document_parser.exceptions import DocumentParserError


def log_background_failure(logger, error, *, stage, **identifiers):
    chain, seen = [], set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        frames = []
        tb = current.__traceback__
        while tb is not None:
            frames.append(f'  File "{tb.tb_frame.f_code.co_filename}", line {tb.tb_lineno}, in {tb.tb_frame.f_code.co_name}')
            tb = tb.tb_next
        # Our controlled error messages are safe; third-party exceptions may
        # embed CV text, request bodies or credentials. Never format them raw.
        message = str(current) if isinstance(current, (WorkflowError, DocumentParserError)) else 'Exception message redacted because it may contain private input.'
        chain.append('Traceback (most recent call last):\n' + '\n'.join(frames) +
            f'\n{type(current).__name__}: {message}')
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    logger.error('Background failure: stage=%s %s code=%s\n%s', stage,
        ' '.join(f'{key}={value}' for key,value in identifiers.items()),
        getattr(error,'code','PROCESSING_FAILED'), '\nCaused by:\n'.join(chain))

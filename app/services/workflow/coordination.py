"""Cross-worker job CAS guard. Never expire/take over another writer's lock.

An unclean process exit requires explicit recovery; reads fail closed meanwhile.
This is not a Mongo multi-document transaction.
"""
import asyncio
import random
import time

from contextlib import asynccontextmanager
from uuid import uuid4

from app.core.exceptions import WorkflowError, require
from app.models.job import Job


_runtime_prefix = ''


def configure_runtime_prefix(prefix):
    global _runtime_prefix
    _runtime_prefix = prefix


def writer_token():
    return _runtime_prefix + uuid4().hex


@asynccontextmanager
async def job_guard(repo, job_id, *, wait_timeout=0):
    """Retry acquisition only, never the guarded writes or another owner's token.

    Zero preserves fail-fast interactive operations. None waits until acquisition
    or task cancellation for background processing. A finite timeout bounds a
    public submission request. Stale locks still require explicit recovery.
    """
    deadline = None if wait_timeout is None else time.monotonic() + wait_timeout
    token = writer_token()
    delay = 0.05
    while True:
        job = await repo.get(Job, job_id)
        require(job is not None and job.deleted_at is None, 'NOT_FOUND', 'Job not found.', 404)
        try:
            job = await repo.transition(job, {'workflow_token': None, 'deleted_at': None}, {'workflow_token': token})
            break
        except WorkflowError as exc:
            if exc.code != 'STATE_CONFLICT' or wait_timeout == 0:
                raise
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                raise WorkflowError('WORKFLOW_BUSY', 'Job is busy; retry the request.') from exc
            pause = random.uniform(delay / 2, delay)
            await asyncio.sleep(pause if remaining is None else min(pause, remaining))
            delay = min(delay * 2, 0.5)
    try:
        yield job
    except Exception as exc:
        await repo.transition(job, {'workflow_token': token}, {'workflow_error': {
            'stage': getattr(exc, 'stage', 'JOB_WORKFLOW'), 'code': getattr(exc, 'code', 'WORKFLOW_FAILED'),
            'message': 'Job workflow did not complete; inspect persisted state before retrying.'}})
        raise
    finally:
        # Only release this writer's token. Do not mask a failed CAS with takeover.
        await repo.transition(job, {'workflow_token': token}, {'workflow_token': None})

"""One private task; never acquires/takes over the parent's kernel writer lock."""
from app.services.process_guard import bind_parent_lifetime
bind_parent_lifetime()

import asyncio
import contextlib
import json
import sys
from types import SimpleNamespace
from beanie import PydanticObjectId
from app.core.api_config import APISettings
from app.core.database import init_db
from app.services.workflow.container import create_services
from app.services.workflow.coordination import configure_runtime_prefix
from .progress import active_progress
from .queue import ProcessingQueue


async def execute(value,protocol):
    settings=APISettings(_env_file=None,**value['settings'])
    connection=await init_db(settings)
    configure_runtime_prefix(value['writer_prefix'])
    def emit(stage):
        protocol.write(json.dumps({'stage':stage})+'\n');protocol.flush()
    token=active_progress.set({'emit':emit})
    try:
        services=create_services(connection.database,settings)
        queue=ProcessingQueue(connection.database,settings,SimpleNamespace(token_prefix=value['owner_prefix']))
        queue.services=services
        task=value['task']
        for key in ('entity_id','target_id'):
            if key in task:task[key]=PydanticObjectId(task[key])
        return await queue.execute(task)
    finally:
        if 'services' in locals():
            protocol.write(json.dumps({'semantic_health':services.jobs.runtime.semantic_health()})+'\n');protocol.flush()
        active_progress.reset(token)
        configure_runtime_prefix('')
        connection.close()


def main():
    protocol=sys.stdout
    try:
        request=sys.stdin.buffer.readline(65537)
        if len(request)>65536:raise ValueError('Task request exceeds budget')
        with contextlib.redirect_stdout(sys.stderr):
            state,code=asyncio.run(execute(json.loads(request),protocol))
    except Exception:
        state,code='RECOVERY_REQUIRED','TASK_WORKER_FAILED'
    protocol.write(json.dumps({'state':state,'code':code})+'\n');protocol.flush()


if __name__=='__main__':main()

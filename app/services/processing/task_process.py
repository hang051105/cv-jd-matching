"""Keep the Mongo queue/engines, isolate one claimed task's native work."""
import asyncio
import json
import os
import re
import signal
import sys
from pathlib import Path
from time import monotonic
from uuid import uuid4

from app.services.process_guard import child_environment,resident_bytes


class TaskProcessFailure(RuntimeError):
    def __init__(self,code,writer_prefix):
        self.code,self.writer_prefix=code,writer_prefix
        super().__init__(code)


class TaskProcessRunner:
    def __init__(self,settings,ownership):
        self.settings,self.owner=settings,ownership

    def _worker_command(self):
        return [sys.executable,'-B','-m','app.services.processing.task_worker']

    async def run(self,task,record):
        settings=self.settings.model_dump(mode='json')
        settings.update(mongo_uri=self.settings.mongo_uri.get_secret_value(),
            jwt_secret=self.settings.jwt_secret.get_secret_value(),semantic_process_isolation=False)
        for key in ('upload_dir','legacy_upload_root','semantic_cache_dir'):
            if settings.get(key):settings[key]=str(Path(settings[key]).resolve())
        prefix=self.owner.token_prefix+'task:'+uuid4().hex+':'
        request=json.dumps({'settings':settings,'writer_prefix':prefix,'owner_prefix':self.owner.token_prefix,
            'task':{key:str(task[key]) for key in ('kind','entity_id','target_id') if task.get(key) is not None}}).encode()+b'\n'
        if len(request)>65536:raise TaskProcessFailure('TASK_CONFIG_INVALID',prefix)
        deadline=monotonic()+self.settings.processing_task_timeout_seconds
        process=None
        try:
            process=await asyncio.create_subprocess_exec(*self._worker_command(),stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,env=child_environment(),limit=16384,
                cwd=Path(__file__).resolve().parents[3])
            process.stdin.write(request)
            await asyncio.wait_for(process.stdin.drain(),timeout=max(.001,deadline-monotonic()))
            process.stdin.close()
            while True:
                if monotonic()>=deadline:raise TaskProcessFailure('TASK_DEADLINE_EXCEEDED',prefix)
                rss=resident_bytes(process.pid)
                record['peak_rss_bytes']=max(record.get('peak_rss_bytes',0),rss)
                if rss>self.settings.processing_task_max_rss_mb*1024*1024:
                    raise TaskProcessFailure('TASK_RSS_EXCEEDED',prefix)
                try:
                    line=await asyncio.wait_for(process.stdout.readline(),timeout=min(.1,max(.001,deadline-monotonic())))
                except asyncio.TimeoutError:
                    continue
                if not line:raise TaskProcessFailure('TASK_WORKER_FAILED',prefix)
                payload=json.loads(line)
                if 'stage' in payload:
                    stage=payload['stage']
                    if not isinstance(stage,str) or not re.fullmatch('[A-Z_]{1,64}',stage):
                        raise ValueError('Invalid stage')
                    record.update(stage=stage,stage_started=monotonic())
                elif 'semantic_health' in payload:
                    record['semantic_health']=payload['semantic_health']
                elif payload.get('state') in ('DONE','FAILED','PENDING','RECOVERY_REQUIRED'):
                    await asyncio.wait_for(process.wait(),timeout=max(.001,deadline-monotonic()))
                    if process.returncode:raise TaskProcessFailure('TASK_WORKER_FAILED',prefix)
                    return payload['state'],payload.get('code')
                else:
                    raise ValueError('Invalid task response')
        except TaskProcessFailure:
            raise
        except asyncio.TimeoutError as exc:
            raise TaskProcessFailure('TASK_DEADLINE_EXCEEDED',prefix) from exc
        except (OSError,ValueError,TypeError) as exc:
            raise TaskProcessFailure('TASK_WORKER_FAILED',prefix) from exc
        finally:
            if process is not None:
                if process.returncode is None:
                    try:os.killpg(process.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                await process.wait()  # Kernel proof before exact-token recovery.

"""Mongo-backed bounded dispatch, idempotent keys and explicit crash recovery."""
import asyncio
import logging
from time import monotonic
from datetime import timedelta

from pymongo import ReturnDocument

from app.models.base import utc_now
from app.models.application import ApplicationSubmission
from app.models.application import Application
from app.models.job import Job, JobVersion
from app.models.candidate import CVExtraction
from app.models.matching_result import MatchingResult
from app.core.exceptions import WorkflowError
from .offline_recovery import OfflineRecovery

logger = logging.getLogger(__name__)


class ProcessingQueue:
    def __init__(self, database, settings, ownership):
        self.db, self.settings, self.owner = database, settings, ownership
        self.collection = database.processing_tasks
        self.workers = []
        self.running = False
        self._active_work = {}
        self.task_runner=None
        if getattr(settings,'processing_task_timeout_seconds',None) is not None:
            from .task_process import TaskProcessRunner
            self.task_runner=TaskProcessRunner(settings,ownership)

    async def enqueue(self, kind, identifier, target=None, *, retry=False, reconcile=False):
        key = f'{kind}:{identifier}' + (f':{target}' if target else '')
        now = utc_now()
        await self.collection.update_one({'_id': key}, {'$setOnInsert': {
            'kind': kind, 'entity_id': identifier, 'target_id': target, 'state': 'PENDING',
            'attempts': 0, 'available_at': now, 'created_at': now, 'updated_at': now}}, upsert=True)
        if retry or reconcile:
            states = ['FAILED', 'DONE'] if retry else ['DONE']
            await self.collection.update_one({'_id': key, 'state': {'$in': states}},
                {'$set': {'state': 'PENDING', 'attempts': 0, 'available_at': now, 'updated_at': now}})

    async def recover(self, services):
        """Called before accepting requests, after acquiring the kernel lock."""
        recovery = OfflineRecovery(services)
        prefix = self.owner.prefix
        async for row in self.db.jobs.find({'workflow_token': {'$regex': '^' + prefix}}):
            await recovery.release_job(row['_id'], row['workflow_token'])
        async for row in self.db.companies.find({'management_token': {'$regex': '^' + prefix}}):
            await recovery.release_company(row['_id'], row['management_token'])
        # Only recover tasks known to have belonged to this protected runtime.
        async for task in self.collection.find({'state': 'RUNNING', 'storage_id': self.owner.storage_id}):
            try:
                if task['kind'] == 'CV':
                    sub = await services.processor.repo.get(ApplicationSubmission, task['entity_id'])
                    if sub and sub.processing_status in ('PROCESSING', 'PROCESSED'):
                        extractions = await services.processor.repo.find(CVExtraction,
                            {'document_id': sub.cv_document_id}, limit=2)
                        results = await services.processor.repo.find(MatchingResult, {'submission_id': sub.id}, limit=2)
                        if not extractions and not results and sub.processing_status == 'PROCESSING':
                            await recovery.reset_unwritten_submission(sub.id, 'PROCESSING')
                        elif len(extractions) == 1 and len(results) <= 1:
                            result = results[0] if results else None
                            await recovery.submission(sub.id, extractions[0].id,
                                result.id if result else None,
                                str(result.id) if result and result.is_active else None, sub.processing_status)
                        else:
                            raise WorkflowError('RECOVERY_REQUIRED', 'Ambiguous artifacts require explicit recovery.')
                elif task['kind'] == 'JD':
                    version = await services.jobs.repo.get(JobVersion, task['entity_id'])
                    if version and version.status == 'EXTRACTING':
                        await recovery.reset_unwritten_jd(version.id, 'EXTRACTING')
                await self.collection.update_one({'_id': task['_id'], 'state': 'RUNNING'},
                    {'$set': {'state': 'PENDING', 'available_at': utc_now(), 'updated_at': utc_now()}})
            except Exception as exc:
                code = getattr(exc, 'code', 'RECOVERY_REQUIRED')
                logger.error('Task requires recovery: task=%s code=%s', task['_id'], code)
                await self.collection.update_one({'_id': task['_id']},
                    {'$set': {'state': 'RECOVERY_REQUIRED', 'error_code': code, 'updated_at': utc_now()}})
                if task['kind'] == 'CV':
                    sub = await services.processor.repo.get(ApplicationSubmission, task['entity_id'])
                    if sub and sub.processing_status == 'PROCESSING':
                        await services.processor.repo.transition(sub, {'processing_status': 'PROCESSING'}, {
                            'processing_status': 'FAILED', 'processing_error': {
                                'stage': 'RECOVERY', 'code': code, 'message': 'Exact persisted artifacts require operator recovery.'}})

    async def reconcile_sources(self):
        # Close the source-write/enqueue crash gap using bounded cursor batches.
        async for row in self.db.application_submissions.find({'processing_status': 'SUBMITTED'}, {'_id': 1}).batch_size(100):
            await self.enqueue('CV', row['_id'])
        async for row in self.db.job_versions.find({'status': 'DRAFT', 'deleted_at': None}, {'_id': 1}).batch_size(100):
            await self.enqueue('JD', row['_id'])
        async for row in self.db.jobs.find({'active_version_id': {'$ne': None}, 'ranking_ready': False,
                'workflow_token': None, 'pending_publication_id': None, 'deleted_at': None}, {'_id': 1, 'active_version_id': 1}).batch_size(100):
            if row.get('active_version_id'):
                await self.enqueue('REMATCH', row['_id'], row['active_version_id'], reconcile=True)

    async def start(self, services):
        self.services = services
        await self.collection.create_index([('state', 1), ('available_at', 1), ('created_at', 1)])
        await self.recover(services)
        await self.reconcile_sources()
        self.running = True
        count=min(self.settings.processing_workers,getattr(self.settings,'processing_task_processes',self.settings.processing_workers))
        self.workers = [asyncio.create_task(self.worker()) for _ in range(count)]
        self.scanner = asyncio.create_task(self.scan())

    async def scan(self):
        while self.running:
            await asyncio.sleep(5)
            try:
                await self.reconcile_sources()
            except Exception:
                logger.exception('Processing queue reconciliation failed')

    async def execute(self, task):
        kind, identifier = task['kind'], task['entity_id']
        job = None
        if kind == 'CV':
            source = await self.services.processor.repo.get(ApplicationSubmission, identifier)
            application = await self.services.processor.repo.get(Application, source.application_id) if source else None
            job = await self.services.processor.repo.get(Job, application.job_id) if application else None
        elif kind == 'JD':
            source = await self.services.jobs.repo.get(JobVersion, identifier)
            job = await self.services.jobs.repo.get(Job, source.job_id) if source else None
        elif kind == 'REMATCH':
            job = await self.services.processor.repo.get(Job, identifier)
        if job and job.workflow_token and not job.workflow_token.startswith(self.owner.token_prefix):
            # A legacy/unowned token cannot occupy every worker indefinitely.
            # Only kernel-proven old runtime tokens are released during startup.
            return 'RECOVERY_REQUIRED', 'UNOWNED_WRITER_GUARD'
        if kind == 'CV':
            await self.services.processor.process(identifier)
            sub = await self.services.processor.repo.get(ApplicationSubmission, identifier)
            if sub and sub.finalization_pending:
                return 'RECOVERY_REQUIRED', 'FINALIZATION_INCOMPLETE'
            if sub and sub.processing_status == 'SUBMITTED':
                return 'PENDING', None
            return ('DONE', None) if sub and sub.processing_status in ('PROCESSED','NEEDS_RESUBMISSION') else ('FAILED',
                sub.processing_error.code if sub and sub.processing_error else 'CV_UNAVAILABLE')
        if kind == 'JD':
            await self.services.jobs.extract(identifier)
            version = await self.services.jobs.repo.get(JobVersion, identifier)
            return ('DONE', None) if version and version.status in ('NEEDS_REVIEW', 'CONFIRMED', 'PUBLISHED', 'SUPERSEDED') else ('FAILED', 'EXTRACTION_FAILED')
        if kind == 'REMATCH':
            job = await self.services.processor.repo.get(Job, identifier)
            if job is None or job.deleted_at is not None or job.active_version_id != task['target_id']:
                return 'DONE', None
            if job.pending_publication_id is not None:
                return 'RECOVERY_REQUIRED', 'PUBLICATION_RECOVERY_REQUIRED'
            await self.services.processor.rematch_job(identifier, task['target_id'])
            job = await self.services.processor.repo.get(Job, identifier)
            return ('DONE', None) if job.ranking_ready else ('FAILED', 'RANKING_INCOMPLETE')
        return 'FAILED', 'UNKNOWN_TASK'

    async def worker(self):
        while self.running:
            try:
                task = await self.collection.find_one_and_update(
                    {'state': 'PENDING', 'available_at': {'$lte': utc_now()}},
                    {'$set': {'state': 'RUNNING', 'boot': self.owner.boot, 'storage_id': self.owner.storage_id,
                        'updated_at': utc_now()}, '$inc': {'attempts': 1}},
                    sort=[('created_at', 1)], return_document=ReturnDocument.AFTER)
                if task is None:
                    await asyncio.sleep(.5)
                    continue
                try:
                    from .progress import active_progress
                    record = dict(started=monotonic(), stage_started=monotonic(), stage=task['kind'])
                    self._active_work[task['_id']] = record
                    progress_token = active_progress.set(record)
                    try:
                        state, code = await self.execute_bounded(task,record)
                    finally:
                        active_progress.reset(progress_token)
                        self._active_work.pop(task['_id'], None)
                except Exception as exc:
                    state, code = 'FAILED', getattr(exc, 'code', 'PROCESSING_FAILED')
                    logger.error('Task failed: task=%s code=%s', task['_id'], code)
                if (state == 'PENDING' or task['kind'] == 'REMATCH' and state == 'FAILED') and task['attempts'] < 3:
                    state = 'PENDING'
                elif state == 'PENDING':
                    state, code = 'FAILED', 'CLAIM_NOT_COMPLETED'
                await self.collection.update_one({'_id': task['_id'], 'state': 'RUNNING', 'boot': self.owner.boot},
                    {'$set': {'state': state, 'error_code': code, 'updated_at': utc_now(),
                        'available_at': utc_now() + timedelta(seconds=min(2 ** task['attempts'], 30))}})
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception('Processing queue polling failed')
                await asyncio.sleep(1)

    @property
    def ready(self):
        return self.running and all(not worker.done() for worker in self.workers) and not self.scanner.done() and not self.progress_snapshot()['stalled']

    def progress_snapshot(self):
        now = monotonic()
        threshold = getattr(self.settings, 'processing_stall_seconds', 300)
        work = list(self._active_work.values())
        return dict(active=len(work), oldest_task_seconds=max((now-r['started'] for r in work), default=0),
            max_stage_seconds=max((now-r['stage_started'] for r in work), default=0),
            stalled=any(now-r['stage_started'] > threshold for r in work),
            observation_limit_seconds=threshold,
            stages=sorted({r['stage'] for r in work}), hard_timeout=self.task_runner is not None,
            task_deadline_seconds=getattr(self.settings,'processing_task_timeout_seconds',None),
            max_worker_rss_bytes=max((r.get('peak_rss_bytes',0) for r in work),default=0))

    async def execute_bounded(self,task,record):
        if self.task_runner is None:
            return await self.execute(task)  # Explicit injected offline test containers.
        from .task_process import TaskProcessFailure
        try:
            return await self.task_runner.run(task,record)
        except TaskProcessFailure as exc:
            # run() has killed/reaped this exact worker and its parent-bound
            # native descendants before any ownership token is released.
            record['semantic_health']={'state':'RECOVERY_PENDING','error_code':exc.code,
                'scope':'BACKGROUND_TASK_TERMINATED'}
            return await self.stopped_task(task,exc)
        finally:
            if 'semantic_health' in record:
                self.services.jobs.runtime.background_semantic_health=record['semantic_health']

    async def stopped_task(self,task,error):
        import re
        from app.services.workflow.coordination import job_guard
        recovery=OfflineRecovery(self.services)
        async for row in self.db.jobs.find({'workflow_token':{'$regex':'^'+re.escape(error.writer_prefix)}}):
            await recovery.release_job(row['_id'],row['workflow_token'])
        if task['kind']=='CV':
            repo=self.services.processor.repo
            sub=await repo.get(ApplicationSubmission,task['entity_id'])
            if sub and sub.processing_status in ('SUBMITTED','PROCESSING'):
                try:
                    await repo.transition(sub,{'processing_status':sub.processing_status},{
                        'processing_status':'FAILED','processing_error':{'stage':'TASK_RUNTIME','code':error.code,
                        'message':'Processing stopped at its resource budget. Resubmit or inspect recovery.'}})
                except WorkflowError as conflict:
                    if conflict.code=='STATE_CONFLICT':return 'RECOVERY_REQUIRED',error.code
                    raise
                app=await repo.get(Application,sub.application_id)
                if app:
                    try:
                        async with job_guard(repo,app.job_id) as job:
                            config=await repo.active_scoring(job.id)
                            await self.services.scoring.rerank_locked(job,config)
                    except WorkflowError:
                        # A context fault/another writer still requires recovery;
                        # never release its guard or fabricate a partial snapshot.
                        return 'RECOVERY_REQUIRED',error.code
                return 'FAILED',error.code
        elif task['kind']=='JD':
            repo=self.services.jobs.repo
            version=await repo.get(JobVersion,task['entity_id'])
            if version and version.status=='EXTRACTING':
                await repo.transition(version,{'status':'EXTRACTING'},{'status':'EXTRACTION_FAILED'})
        return 'RECOVERY_REQUIRED',error.code

    async def stop(self):
        self.running = False
        tasks = [*self.workers, getattr(self, 'scanner', None)]
        tasks = [task for task in tasks if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def dispatch(container, background, kind, identifier, target=None, *, retry=False, reconcile=False):
    if getattr(container, 'queue', None) is not None:
        await container.queue.enqueue(kind, identifier, target, retry=retry, reconcile=reconcile)
    else:
        # Explicitly injected offline containers do not own a production runtime.
        operation = {'CV': container.processor.process, 'JD': container.jobs.extract,
            'REMATCH': container.processor.rematch_job}[kind]
        background.add_task(operation, identifier, *([target] if target else []))

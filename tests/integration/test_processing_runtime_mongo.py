"""Real Mongo budgets, persistent task keys and writer ownership fencing."""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import SecretStr
from starlette.requests import Request

from app.services.processing.queue import ProcessingQueue
from app.services.processing.ownership import RuntimeOwnership
from app.services.workflow.rate_limits import RequestLimits


def test_persistent_queue_idempotency_and_atomic_rate_limit(mongo_uri):
    async def run():
        client = AsyncIOMotorClient(mongo_uri)
        name = 'test_processing_runtime_' + uuid4().hex
        db = client[name]
        settings = SimpleNamespace(jwt_secret=SecretStr('test-secret-' * 4), trusted_proxy_networks='',
            auth_rate_limit=3, public_apply_rate_limit=3, registration_rate_limit=3, tracking_rate_limit=3,
            max_pending_tasks=100)
        owner = SimpleNamespace(storage_id='test-storage', boot='test-boot')
        try:
            queue = ProcessingQueue(db, settings, owner)
            await asyncio.gather(*(queue.enqueue('CV', 'one-submission') for _ in range(16)))
            assert await db.processing_tasks.count_documents({}) == 1
            restarted = ProcessingQueue(db, settings, owner)
            await restarted.enqueue('CV', 'one-submission')
            assert await db.processing_tasks.count_documents({}) == 1
            await queue.enqueue('REMATCH', 'job', 'version')
            await db.processing_tasks.update_one({'_id': 'REMATCH:job:version'}, {'$set': {'state': 'DONE', 'attempts': 3}})
            await queue.enqueue('REMATCH', 'job', 'version', reconcile=True)
            task = await db.processing_tasks.find_one({'_id': 'REMATCH:job:version'})
            assert task['state'] == 'PENDING' and task['attempts'] == 0
            for state in ('FAILED', 'RECOVERY_REQUIRED', 'RUNNING'):
                await db.processing_tasks.update_one({'_id': task['_id']}, {'$set': {'state': state}})
                await queue.enqueue('REMATCH', 'job', 'version', reconcile=True)
                assert (await db.processing_tasks.find_one({'_id': task['_id']}))['state'] == state
            limits = RequestLimits(db, settings)
            await limits.initialize()
            request = Request({'type': 'http', 'method': 'POST', 'path': '/auth/login',
                'headers': [], 'client': ('203.0.113.10', 1234), 'server': ('test', 80), 'scheme': 'http'})
            results = await asyncio.gather(*(limits.check(request) for _ in range(10)))
            assert sum(result is None for result in results) == 3
            assert all(result[0] == 429 and result[3] > 0 for result in results if result is not None)
            rows = await db.request_budgets.find({}).to_list(length=10)
            assert len(rows) == 1 and '203.0.113.10' not in str(rows)
        finally:
            assert name.startswith('test_processing_runtime_')
            await client.drop_database(name)
            client.close()
    asyncio.run(run())


def test_writer_lock_blocks_second_process_and_different_storage(mongo_uri, tmp_path):
    pytest.importorskip('fcntl')
    async def run():
        client = AsyncIOMotorClient(mongo_uri)
        name = 'test_processing_runtime_' + uuid4().hex
        first = RuntimeOwnership(tmp_path / 'first', name)
        second = RuntimeOwnership(tmp_path / 'first', name)
        unrelated = RuntimeOwnership(tmp_path / 'different', name)
        try:
            first.acquire()
            await first.register(client[name])
            with pytest.raises(RuntimeError, match='Another backend writer'):
                second.acquire()
            unrelated.acquire()
            with pytest.raises(RuntimeError, match='different upload filesystem'):
                await unrelated.register(client[name])
            storage = first.storage_id
            first.close()
            second.acquire()
            assert second.storage_id == storage and second.boot != first.boot
            await second.register(client[name])
        finally:
            first.close()
            second.close()
            unrelated.close()
            await client.drop_database(name)
            client.close()
    asyncio.run(run())


def test_soft_capacity_threshold_rejects_at_limit_and_accepts_after_backlog_falls(mongo_uri):
    async def run():
        client = AsyncIOMotorClient(mongo_uri)
        name = 'test_processing_runtime_' + uuid4().hex
        db = client[name]
        settings = SimpleNamespace(jwt_secret=SecretStr('test-secret-' * 4), trusted_proxy_networks='',
            public_apply_rate_limit=60, max_pending_tasks=2)
        request = Request({'type': 'http', 'method': 'POST', 'path': '/public/jobs/fixture/apply',
            'headers': [], 'client': ('203.0.113.10', 1234), 'server': ('test', 80), 'scheme': 'http'})
        try:
            await db.processing_tasks.insert_many([{'_id':'one','state':'PENDING'}, {'_id':'two','state':'RUNNING'}])
            limits = RequestLimits(db, settings)
            response = await limits.check(request)
            assert response[0] == 503 and response[1] == 'PROCESSING_CAPACITY' and response[3] == 30
            assert await db.request_budgets.count_documents({}) == 0
            await db.processing_tasks.update_one({'_id':'one'}, {'$set': {'state':'DONE'}})
            assert await limits.check(request) is None
        finally:
            assert name.startswith('test_processing_runtime_')
            await client.drop_database(name)
            client.close()
    asyncio.run(run())

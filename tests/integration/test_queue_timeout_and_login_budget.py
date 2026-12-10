import asyncio
from types import SimpleNamespace
import sys

import httpx
import pytest

from app.api.application import create_http_app
from app.core.api_config import APISettings
from app.models.application import ApplicationSubmission
from app.schemas.workflow import ApplyProfile
from app.services.processing.queue import ProcessingQueue
from app.services.processing.ownership import RuntimeOwnership
from app.services.workflow.coordination import configure_runtime_prefix
from app.services.workflow.rate_limits import RequestLimits
from scripts.real_runtime_smoke import pdf_bytes
from tests.integration.test_persistence import isolated_db
from tests.integration.test_workflow_e2e_mongo_http import seed_runtime,login,publish,ranking

pytestmark=pytest.mark.integration


def settings_for(db,uri,tmp_path):
    return APISettings(_env_file=None,mongo_uri=uri,mongo_db_name=db.name,
        jwt_secret='synthetic-test-secret-at-least-32-bytes',semantic_enabled=False,
        language_conversion_version='synthetic-language',upload_dir=tmp_path,auth_rate_limit=3)


@pytest.mark.skipif(not sys.platform.startswith('linux'),reason='Production task isolation requires Docker/Linux')
def test_queue_hard_timeout_keeps_other_candidates_ranked_then_next_task_succeeds(mongo_uri,tmp_path,monkeypatch):
    async def run():
        async with isolated_db(mongo_uri) as db:
            container=await seed_runtime(db,tmp_path,mongo_uri)
            settings=settings_for(db,mongo_uri,tmp_path)
            owner=RuntimeOwnership(tmp_path,db.name);owner.acquire()
            try:
                await owner.register(db);configure_runtime_prefix(owner.token_prefix)
                queue=ProcessingQueue(db,settings,owner);queue.services=container
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_http_app(container)),base_url='http://test') as client:
                    headers=await login(client);job=await publish(client,headers,'Synthetic Task Budget Developer')
                    async def submit(label):
                        return await container.apply.submit(job['public_slug'],ApplyProfile(full_name=label,
                            email=label.lower()+'@example.test',phone='000',address='Synthetic'),
                            pdf_bytes('Skills\nPython Docker SQL\nProfessional software engineering and backend services experience.'),'synthetic.pdf')
                    a=await submit('A')
                    assert await queue.execute_bounded({'kind':'CV','entity_id':a.id},{})==('DONE',None)
                    b=await submit('B')
                    command=queue.task_runner._worker_command
                    settings.processing_task_timeout_seconds=.5
                    monkeypatch.setattr(queue.task_runner,'_worker_command',lambda:[sys.executable,'-B','-c','import ctypes; ctypes.CDLL(None).sleep(30)'])
                    assert await queue.execute_bounded({'kind':'CV','entity_id':b.id},{})==('FAILED','TASK_DEADLINE_EXCEEDED')
                    assert (await ApplicationSubmission.get(b.id)).processing_error.code=='TASK_DEADLINE_EXCEEDED'
                    await ranking(client,headers,job,2,1)
                    settings.processing_task_timeout_seconds=300
                    monkeypatch.setattr(queue.task_runner,'_worker_command',command)
                    c=await submit('C')
                    assert await queue.execute_bounded({'kind':'CV','entity_id':c.id},{})==('DONE',None)
                    await ranking(client,headers,job,3,2)
                    assert queue.progress_snapshot()['hard_timeout'] is True
            finally:
                configure_runtime_prefix('');owner.close()
    asyncio.run(run())


def test_many_ip_failures_share_account_budget_without_locking_correct_login(mongo_uri,tmp_path):
    async def run():
        async with isolated_db(mongo_uri) as db:
            container=await seed_runtime(db,tmp_path,mongo_uri)
            limits=RequestLimits(db,settings_for(db,mongo_uri,tmp_path));await limits.initialize()
            container.limits=limits
            app=create_http_app(container)
            statuses=[]
            for i in range(8):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,client=(f'198.51.100.{i+1}',1)),base_url='http://test') as client:
                    result=await client.post('/auth/login',json={'email':'recruiter@example.test','password':'wrong-password'})
                    statuses.append(result.status_code)
            assert statuses==[401]*3+[429]*5
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,client=('203.0.113.100',1)),base_url='http://test') as client:
                assert await login(client)  # Correct credentials bypass failure-only aggregate.
            rows=await db.request_budgets.find({}).to_list(length=None)
            assert rows and all('@example.test' not in str(row) and '198.51.100.' not in str(row) for row in rows)
    asyncio.run(run())

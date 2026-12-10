"""B15 OPS-08/09: unit contracts; optional isolated Mongo admission tests."""
import asyncio
import os
from types import SimpleNamespace
from uuid import uuid4
import pytest
from pydantic import SecretStr
from starlette.requests import Request
from pymongo.errors import DuplicateKeyError
from app.services.workflow.rate_limits import RequestLimits


def request(ip='203.0.113.1',headers=(),path='/auth/login',method='POST'):
    return Request({'type':'http','method':method,'path':path,'headers':headers,
        'client':(ip,1234),'server':('fixture',80),'scheme':'http'})


def settings(proxy=''):
    return SimpleNamespace(jwt_secret=SecretStr('unit-secret-'*4),trusted_proxy_networks=proxy,
        auth_rate_limit=3,registration_rate_limit=3,public_apply_rate_limit=3,tracking_rate_limit=3,max_pending_tasks=100)


class BudgetResponses:
    """A storage-response double, not a Mongo atomicity/runtime simulation."""
    def __init__(self,rows):self.rows=iter(rows);self.calls=[]
    async def find_one_and_update(self,query,update,**kwargs):
        self.calls.append((query,update,kwargs))
        row=next(self.rows)
        if isinstance(row,Exception):raise row
        return row

@pytest.mark.parametrize('peer,proxy,headers,expected', [
    ('203.0.113.1','',[(b'x-real-ip',b'198.51.100.2')],'203.0.113.1'),
    ('203.0.113.1','10.0.0.0/8',[(b'x-real-ip',b'198.51.100.2')],'203.0.113.1'),
    ('10.0.0.1','10.0.0.0/8',[(b'x-real-ip',b'198.51.100.2')],'198.51.100.2'),
    ('10.0.0.1','10.0.0.0/8',[(b'x-forwarded-for',b'198.51.100.2')],'10.0.0.1'),
    ('10.0.0.1','10.0.0.0/8',[(b'x-real-ip',b'198.51.100.2, 203.0.113.1')],'10.0.0.1'),
    ('10.0.0.1','10.0.0.0/8',[(b'x-real-ip',b'invalid')],'10.0.0.1'),
])
def test_ops08_forwarded_spoof(peer,proxy,headers,expected):
    assert RequestLimits(None,settings(proxy)).client_ip(request(peer,headers))==expected

@pytest.mark.parametrize('milliseconds,expected', [(1,1),(999,1),(1000,1),(1001,2),(59999,60)])
def test_ops08_retry_after_rounds_up(milliseconds,expected):
    store=BudgetResponses([{'allowed':False,'retry_after_ms':milliseconds}])
    limits=RequestLimits(SimpleNamespace(request_budgets=store),settings())
    response=asyncio.run(limits.check(request()))
    assert response[0]==429 and response[3]==expected


def test_ops08_duplicate_insert_retries_atomic_update_without_allowing():
    store=BudgetResponses([DuplicateKeyError('race'),{'allowed':False,'retry_after_ms':1234}])
    limits=RequestLimits(SimpleNamespace(request_budgets=store),settings())
    response=asyncio.run(limits.check(request()))
    assert response[0]==429
    assert store.calls[0][0]==store.calls[1][0]
    assert store.calls[0][2]['upsert'] is True and store.calls[1][2]['upsert'] is False


def test_ops09_account_ip_keys_do_not_lock_other_ips_or_leak_identity():
    store=BudgetResponses([{'allowed':True} for _ in range(4)])
    limits=RequestLimits(SimpleNamespace(request_budgets=store),settings())
    async def run():
        await limits.check_account(request(),'Person@Example.org')
        await limits.check_account(request(),'person@example.org')
        await limits.check_account(request('203.0.113.2'),'person@example.org')
        await limits.check_account(request(),'other@example.org')
    asyncio.run(run())
    keys=[call[0]['_id'] for call in store.calls]
    assert keys[0]==keys[1] and len(set(keys))==3
    assert all(len(key)==64 for key in keys)
    assert 'example.org' not in str(store.calls) and '203.0.113.' not in str(store.calls)


def test_ops08_nonpost_does_not_consume_budget():
    limits=RequestLimits(None,settings())
    assert asyncio.run(limits.check(request(method='GET'))) is None


def test_ops09_login_endpoint_uses_validated_identity_and_generic_rate_error():
    pytest.importorskip('fastapi',reason='NOT_VERIFIED: FastAPI missing in current interpreter')
    from app.api.auth import login
    from app.schemas.workflow import LoginRequest
    calls=[]
    class Limits:
        async def check_account(self,req,email):
            calls.append(email)
            return 429,'RATE_LIMITED','Please retry later.',7
    class Auth:
        async def login(self,payload):raise AssertionError('Denied request must not authenticate')
    result=asyncio.run(login(LoginRequest(email='person@example.org',password='dummy-password'),request(),
        container=SimpleNamespace(limits=Limits(),auth=Auth())))
    assert calls==['person@example.org'] and result.status_code==429
    assert result.headers['retry-after']=='7'


@pytest.mark.skipif(os.environ.get('RUN_MONGO_INTEGRATION')!='1',reason='NOT_VERIFIED: requires explicit RUN_MONGO_INTEGRATION=1 and TEST_MONGO_URI')
def test_ops08_real_mongo_rolling_boundary_and_concurrency():
    from motor.motor_asyncio import AsyncIOMotorClient
    from datetime import datetime,timedelta,timezone
    uri=os.environ.get('TEST_MONGO_URI')
    assert uri, 'TEST_MONGO_URI required; never use application DB'
    async def run():
        client=AsyncIOMotorClient(uri)
        name='test_handoff_budgets_'+uuid4().hex
        db=client[name]
        limits=RequestLimits(db,settings())
        try:
            await limits.initialize()
            outcomes=await asyncio.gather(*(limits._budget('fixture','same-peer',3,60) for _ in range(16)))
            assert sum(v is None for v in outcomes)==3
            assert all(v[0]==429 and 1<=v[3]<=60 for v in outcomes if v is not None)
            row=await db.request_budgets.find_one({})
            assert len(row['hits'])==3
            # A new wall-clock minute cannot reset the stable identity bucket:
            # recent accepted hits remain live; then expiration frees capacity.
            recent=datetime.now(timezone.utc)-timedelta(seconds=1)
            await db.request_budgets.update_one({'_id':row['_id']},{'$set':{'hits':[recent]*3}})
            assert (await limits._budget('fixture','same-peer',3,60))[0]==429
            stale=datetime.now(timezone.utc)-timedelta(seconds=61)
            await db.request_budgets.update_one({'_id':row['_id']},{'$set':{'hits':[stale]*3}})
            outcomes=await asyncio.gather(*(limits._budget('fixture','same-peer',3,60) for _ in range(8)))
            assert sum(v is None for v in outcomes)==3
        finally:
            assert name.startswith('test_handoff_budgets_')
            await client.drop_database(name)
            client.close()
    asyncio.run(run())

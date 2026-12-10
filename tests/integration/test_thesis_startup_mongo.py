import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId

from app.services.processing.recovery import ProcessingRecovery
from tests.integration.test_persistence import isolated_db, seed_fixture

pytestmark = pytest.mark.integration


def test_startup_keyset_dispatches_all_unstarted_rows_without_resetting_interrupted_work(mongo_uri):
    async def run():
        async with isolated_db(mongo_uri) as db:
            f = await seed_fixture()
            await db.application_submissions.update_one({'_id':f['submission'].id},{'$set':{'processing_status':'PROCESSED'}})
            base = f['submission'].model_dump(by_alias=True)
            ids = []
            for number in range(2,207):
                identifier = ObjectId(); ids.append(identifier)
                await db.application_submissions.insert_one(base | {'_id':identifier,'version_number':number,
                    'processing_status':'SUBMITTED','cv_extraction_id':None})
            interrupted = ObjectId()
            await db.application_submissions.insert_one(base | {'_id':interrupted,'version_number':207,'processing_status':'PROCESSING'})
            draft = ObjectId(); extracting = ObjectId()
            template = f['version'].model_dump(by_alias=True)
            await db.job_versions.insert_one(template | {'_id':draft,'version_number':2,'status':'DRAFT'})
            await db.job_versions.insert_one(template | {'_id':extracting,'version_number':3,'status':'EXTRACTING'})
            async def process(identifier):
                await db.application_submissions.update_one({'_id':identifier},{'$set':{'processing_status':'PROCESSING'}})
            cv = AsyncMock(side_effect=process); jd = AsyncMock()
            recovery = ProcessingRecovery(None,SimpleNamespace(process=cv),SimpleNamespace(extract=jd))
            await recovery.start_pending(db)
            await asyncio.gather(*list(recovery.tasks))
            assert set(call.args[0] for call in cv.await_args_list) == set(ids)
            assert cv.await_count == 205
            jd.assert_awaited_once_with(draft)
            assert (await db.application_submissions.find_one({'_id':interrupted}))['processing_status'] == 'PROCESSING'
            assert (await db.job_versions.find_one({'_id':extracting}))['status'] == 'EXTRACTING'
            await recovery.stop()
    asyncio.run(run())

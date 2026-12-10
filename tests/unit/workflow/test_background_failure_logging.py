import asyncio
import logging

import pytest

from .test_application_processing import setup, submit

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_background_failure_logs_stage_identifiers_and_safe_traceback(tmp_path,caplog):
    async def run():
        e=await setup(tmp_path)
        sub=await submit(e)
        async def fail(*args,**kwargs):
            raise RuntimeError('RAW_CV_PRIVATE password=secret JWT=private-token')
        e.pipeline.match=fail
        with caplog.at_level(logging.ERROR):
            await e.processor.process(sub.id)
        assert 'MATCHING' in caplog.text
        assert str(sub.id) in caplog.text
        assert str(sub.application_id) in caplog.text
        assert 'RuntimeError' in caplog.text
        assert 'Traceback' in caplog.text
        assert 'RAW_CV_PRIVATE' not in caplog.text
        assert 'private-token' not in caplog.text
        assert 'password=secret' not in caplog.text
    asyncio.run(run())

import asyncio
import json
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from starlette.datastructures import UploadFile

from app.api.uploads import read_upload
from app.core.exceptions import WorkflowError
from app.models.application import ApplicationSubmission
from app.services.document_parser.limits import MAX_UPLOAD_BYTES
from .test_api_workflows import fixture

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_upload_size_metadata_rejects_before_reading():
    upload=UploadFile(BytesIO(b''),size=MAX_UPLOAD_BYTES+1)
    upload.read=AsyncMock()
    with pytest.raises(WorkflowError) as rejected:asyncio.run(read_upload(upload))
    assert rejected.value.code=='UPLOAD_TOO_LARGE'
    upload.read.assert_not_awaited()


def test_unknown_size_uses_bounded_read():
    upload=UploadFile(BytesIO(b''))
    upload.read=AsyncMock(return_value=b'x'*(MAX_UPLOAD_BYTES+1))
    with pytest.raises(WorkflowError):asyncio.run(read_upload(upload))
    upload.read.assert_awaited_once_with(MAX_UPLOAD_BYTES+1)


@pytest.mark.parametrize('path', ['apply','preview','version','reviewed'])
def test_all_upload_routes_reject_oversized_content(tmp_path,path):
    e,client=fixture(tmp_path)
    fields={'full_name':'Test','email':'test@example.test','phone':'111','address':'Test'} if path=='apply' else {'taxonomy_version':'t1'}
    urls={'apply':'/public/jobs/job/apply','preview':'/jobs/preview','version':f'/jobs/{e.job.id}/versions','reviewed':f'/jobs/{e.job.id}/reviewed-preview'}
    if path=='reviewed':
        fields['interpretation']=json.dumps(dict(mentions=[],requirement_atoms=[],requirement_clauses=[],review_items=[]))
    with client:
        response=client.post(urls[path],headers={'Authorization':'Bearer recruiter'},data=fields,
            files={'cv' if path=='apply' else 'file':('test.pdf',b'%PDF-'+b'x'*MAX_UPLOAD_BYTES,'application/pdf')})
    assert response.status_code==422 and response.json()['error']['code']=='UPLOAD_TOO_LARGE'
    assert not asyncio.run(e.repo.find(ApplicationSubmission,{}))

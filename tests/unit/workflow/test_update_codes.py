import pytest

from app.services.applications.capabilities import digest,issue,issue_update_code,update_token_format,valid


def test_issued_human_and_historical_opaque_codes_pass_format_and_digest():
    human,stored = issue_update_code()
    for value in (human,human.lower(),human.replace('-',''),human.replace('-',' ')):
        assert update_token_format(value)
        assert valid(value,stored)
    legacy,legacy_hash = issue()
    assert update_token_format(legacy) and valid(legacy,legacy_hash)
    assert not valid(human,legacy_hash)
    assert not valid(legacy,stored)


@pytest.mark.parametrize('value',[None,'','short','A'*11,'A'*13,'0'*12,'I'*12,'A'*129,123])
def test_invalid_code_shapes_do_not_pass_request_validation(value):
    assert not update_token_format(value)


@pytest.mark.usefixtures('offline_documents')
def test_http_accepts_its_own_issued_update_code_and_rejects_wrong_code(tmp_path):
    from tests.unit.workflow.test_api_workflows import fixture
    e,client = fixture(tmp_path)
    fields={'full_name':'Synthetic','email':'synthetic@example.test','phone':'000','address':'Synthetic'}
    def submit(token=None):
        return client.post('/public/jobs/job/apply',data=fields | ({'update_token':token} if token else {}),
            files={'cv':('synthetic.pdf',b'%PDF-1.4 synthetic parser fixture','application/pdf')})
    with client:
        first = submit()
        assert first.status_code==202,first.text
        token = first.json()['update_token']
        second = submit(token)
        assert second.status_code==202,second.text
        # Valid shape is not authorization; a different digest must be rejected.
        wrong = '2222-2222-2222' if token!='2222-2222-2222' else '3333-3333-3333'
        denied = submit(wrong)
        assert denied.status_code==403 and denied.json()['error']['code']=='UPDATE_TOKEN_REQUIRED'

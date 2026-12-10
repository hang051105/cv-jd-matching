from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.api.application import create_http_app
from app.core.exceptions import WorkflowError
from app.services.workflow.access import Actor


def test_public_registration_cannot_supply_privileged_fields_and_status_uses_body():
    service = SimpleNamespace(submit=AsyncMock(return_value={'status':'PENDING','receipt':'a'*43}),
        status=AsyncMock(return_value={'status':'APPROVED','company_code':'12345678'}))
    with TestClient(create_http_app(SimpleNamespace(company_registration=service))) as client:
        payload = {'name':'Acme','address':'123 Main St','tax_number':'0012345678','contact_name':'An','contact_email':'a@b.test','contact_phone':'123'}
        assert client.post('/public/company-registrations', json=payload).status_code == 201
        assert service.submit.call_args.args[0].tax_number == '0012345678'
        assert client.post('/public/company-registrations', json={k:v for k,v in payload.items() if k != 'address'}).status_code == 422
        assert client.post('/public/company-registrations', json=payload | {'address':'   '}).status_code == 422
        extra = {'website':' https://acme.example/path ', 'industry':' Finance ', 'company_size':'51-200', 'contact_position':' HR Manager '}
        assert client.post('/public/company-registrations', json=payload | extra).status_code == 201
        submitted = service.submit.call_args.args[0]
        assert submitted.website == 'https://acme.example/path'
        assert submitted.industry == 'Finance' and submitted.company_size == '51-200'
        assert submitted.contact_position == 'HR Manager'
        for invalid in [{'website':'javascript:alert(1)'}, {'website':'not a url'}, {'company_size':'unknown'}]:
            assert client.post('/public/company-registrations', json=payload | invalid).status_code == 422
        assert client.post('/public/company-registrations', json=payload | {'tax_number':'   '}).status_code == 422
        assert client.post('/public/company-registrations', json={k:v for k,v in payload.items() if k != 'tax_number'}).status_code == 422
        assert client.post('/public/company-registrations', json=payload | {'company_code':'12345678'}).status_code == 422
        response = client.post('/public/company-registrations/status', json={'receipt':'a'*43})
        assert response.json() == {'status':'APPROVED','company_code':'12345678'}
        assert client.post('/public/company-registrations/status', json={'receipt':'x'}).status_code == 422
        assert client.post('/admin/companies/'+'a'*24+'/approve').status_code == 401
        assert client.patch('/auth/me', json={'name':'New','email':'n@b.test'}).status_code == 401



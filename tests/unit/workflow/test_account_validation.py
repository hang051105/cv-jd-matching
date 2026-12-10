import pytest
from pydantic import ValidationError

from app.schemas.workflow import RegisterRequest, ApplyProfile, ProfileUpdate, LoginRequest, JobCreate, JDPreviewCreate, CompanyCreate


@pytest.mark.parametrize('schema,fields', [
    (RegisterRequest,dict(company_code='12345678',name='Recruiter',password='password')),
    (ApplyProfile,dict(full_name='Candidate',phone='123',address='Address')),
])
def test_email_validation_consistent(schema,fields):
    for email in ('invalid','a@@b.test','a b@example.test','a@b.test\nheader','a'*255+'@b.test'):
        with pytest.raises(ValidationError):schema(email=email,**fields)
    assert schema(email=' person@example.test ',**fields).email=='person@example.test'


def test_new_password_minimum_and_legacy_login():
    with pytest.raises(ValidationError):
        RegisterRequest(company_code='12345678',name='Recruiter',email='a@b.test',password='short')
    with pytest.raises(ValidationError):
        ProfileUpdate(name='Recruiter',email='a@b.test',new_password='short')
    assert RegisterRequest(company_code='12345678',name='Recruiter',email='a@b.test',password='12345678')
    assert ProfileUpdate(name='Recruiter',email='a@b.test',new_password='12345678',current_password='x')
    assert LoginRequest(email='a@b.test',password='x')


@pytest.mark.parametrize('schema,fields,field,limit', [
    (RegisterRequest,dict(company_code='12345678',name='Recruiter',email='a@b.test',password='password'),'name',150),
    (ApplyProfile,dict(full_name='Candidate',email='a@b.test',phone='123',address='Address'),'full_name',150),
    (ApplyProfile,dict(full_name='Candidate',email='a@b.test',phone='123',address='Address'),'phone',40),
    (ApplyProfile,dict(full_name='Candidate',email='a@b.test',phone='123',address='Address'),'address',500),
    (JobCreate,dict(title='Job'),'title',200),
    (JDPreviewCreate,dict(raw_jd_text='JD',title='Job'),'title',200),
    (CompanyCreate,dict(name='Company'),'name',200),
])
def test_text_boundary(schema,fields,field,limit):
    assert schema(**(fields|{field:'a'*limit}))
    with pytest.raises(ValidationError):schema(**(fields|{field:'a'*(limit+1)}))

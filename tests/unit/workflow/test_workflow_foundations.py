from types import SimpleNamespace

import pytest

from app.core.exceptions import WorkflowError
from app.core.security import hash_password, verify_password
from app.domain.common import ReviewItem
from app.domain.entity import EntityMention
from app.domain.evidence import Evidence
from app.domain.requirement import RequirementAtom, RequirementClause, RequirementExpression
from app.schemas.workflow import InterpretationPatch, RegisterRequest, ApplyProfile
from app.services.workflow.access import Actor, authorize_job
from app.services.workflow.storage import LocalDocumentStorage
from app.services.jobs.review_validation import validate_interpretation


def test_company_shared_access_not_created_by():
    job = SimpleNamespace(company_id='A', created_by='creator', deleted_at=None)
    assert authorize_job(Actor('colleague', 'RECRUITER', 'A'), job) is job
    with pytest.raises(WorkflowError) as error:
        authorize_job(Actor('admin', 'ADMIN', None), job)
    assert error.value.status_code == 403
    with pytest.raises(WorkflowError) as error:
        authorize_job(Actor('creator', 'RECRUITER', 'B'), job)
    assert error.value.status_code == 403
    job.deleted_at = 'deleted'
    with pytest.raises(WorkflowError) as error:
        authorize_job(Actor('admin', 'ADMIN', None), job)
    assert error.value.status_code == 404


def interpretation():
    ev = Evidence(document_id='jd', text='Python', start=0, end=6)
    return InterpretationPatch(mentions=[EntityMention(id='m', entity_type='TECHNICAL_SKILL', surface='Python',
        normalization_method='UNRESOLVED', evidence=ev)],
        requirement_atoms=[RequirementAtom(id='a', category='technical', mention_ids=['m'], evidence=[ev])],
        requirement_clauses=[RequirementClause(id='c', requiredness='REQUIRED',
            expression=RequirementExpression(type='ATOM', atom_id='a'), evidence=[ev])],
        review_items=[ReviewItem(id='review', message='Review', mandatory=True, resolved=True)])


def test_confirm_rejects_unknown_grouping_and_requires_mandatory_reviews():
    data = interpretation()
    with pytest.raises(WorkflowError) as unresolved:
        validate_interpretation(data, 'jd', 'Python', ready=True)
    assert unresolved.value.code == 'CUSTOM_REVIEW_REQUIRED'
    from app.services.jobs.custom_review import stamp_custom
    data.requirement_atoms[0].resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(data, SimpleNamespace(id='recruiter'))
    validate_interpretation(data, 'jd', 'Python', ready=True)
    data.review_items[0].resolved = False
    with pytest.raises(WorkflowError, match='Mandatory'):
        validate_interpretation(data, 'jd', 'Python', ready=True)
    data.review_items[0].resolved = True
    data.requirement_clauses[0].expression = RequirementExpression(type='AMBIGUOUS', source_text='Python')
    validate_interpretation(data, 'jd', 'Python')  # permitted for review, never auto-resolved
    data.review_items.append(ReviewItem(id='ambiguity', message='AMBIGUOUS_INTERPRETATION: source grouping', mandatory=True))
    with pytest.raises(WorkflowError) as ambiguity:
        validate_interpretation(data, 'jd', 'Python', ready=True)
    assert ambiguity.value.code == 'AMBIGUOUS_REQUIREMENT'
    assert data.requirement_clauses[0].expression.type == 'AMBIGUOUS'
    assert not data.review_items[-1].resolved


@pytest.mark.parametrize('corruption', ['mention', 'atom', 'evidence', 'duplicate'])
def test_review_rejects_broken_references(corruption):
    data = interpretation()
    if corruption == 'mention':
        data.requirement_atoms[0].mention_ids = ['unknown']
    elif corruption == 'atom':
        data.requirement_clauses[0].expression.atom_id = 'unknown'
    elif corruption == 'evidence':
        data.mentions[0].evidence.document_id = 'other'
    else:
        data.mentions.append(data.mentions[0].model_copy())
    with pytest.raises(WorkflowError):
        validate_interpretation(data, 'jd', 'Python')


def test_password_hash_is_salted_and_verifiable():
    first, second = hash_password('a password'), hash_password('a password')
    assert first != second
    assert verify_password('a password', first)
    assert not verify_password('wrong', first)
    assert not verify_password('a password', 'malformed')


def test_register_cannot_supply_admin_or_approved_status():
    from pydantic import ValidationError
    data = dict(company_code='12345678', name='Name', email='user@example.test', password='pw')
    for field, value in [('role', 'ADMIN'), ('account_status', 'APPROVED')]:
        with pytest.raises(ValidationError):
            RegisterRequest(**data, **{field: value})


@pytest.mark.parametrize('field', ['full_name', 'email', 'phone', 'address'])
def test_apply_requires_nonblank_form_fields(field):
    from pydantic import ValidationError
    values = dict(full_name='Name', email='a@example.test', phone='123', address='City')
    values[field] = '  '
    with pytest.raises(ValidationError):
        ApplyProfile(**values)


def test_storage_pdf_only_original_bytes_and_path_safety(tmp_path):
    storage = LocalDocumentStorage(tmp_path / 'uploads')
    content = b'%PDF-1.7\nsynthetic fixture; deep validation belongs to parser'
    path, digest = storage.save(content, cv=True)
    assert storage.read(path) == content and len(digest) == 64
    other = tmp_path / 'private.txt'
    other.write_text('private')
    with pytest.raises(WorkflowError):
        storage.read(other)
    for content in (b'', b'PK\x03\x04docx', b'not pdf'):
        with pytest.raises(WorkflowError):
            storage.save(content, cv=True)


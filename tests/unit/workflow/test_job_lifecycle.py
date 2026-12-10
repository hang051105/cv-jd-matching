import asyncio
from types import SimpleNamespace

import pytest
from beanie import PydanticObjectId

from app.core.exceptions import WorkflowError
from app.domain.common import ReviewItem
from app.domain.document import ParsedDocument, DocumentType
from app.domain.entity import EntityMention
from app.domain.requirement import JDExtractionResult, RequirementAtom, RequirementClause, RequirementExpression
from app.domain.evidence import Evidence
from app.models.company import Company
from app.models.job import Job, JobVersion, JobVersionStatus
from app.schemas.workflow import JobCreate, InterpretationPatch
from app.services.document_parser.types import ParseResult
from app.services.jobs.job_version_service import JobWorkflowService
from app.services.workflow.access import Actor
from app.services.workflow.storage import LocalDocumentStorage
from .fakes import MemoryRepository

pytestmark = pytest.mark.usefixtures('offline_documents')


class Runtime:
    def __init__(self):
        self.parser = SimpleNamespace(parse_text=lambda text: ParseResult(
            ParsedDocument(canonical_text=text, parsing_method='TEXT'), DocumentType.JD))

    async def taxonomy(self, version):
        if version not in ('t1', 't2'):
            raise WorkflowError('TAXONOMY_NOT_PUBLISHED', 'Not published.')

    async def jd_extractor(self, version):
        from app.services.jd_extractor.structure import EXTRACTOR_VERSION
        return SimpleNamespace(extract=lambda doc, document_id: JDExtractionResult(document_id=document_id,
            taxonomy_version=version, extractor_version=EXTRACTOR_VERSION,
            mentions=[EntityMention(id='target', entity_type='TECHNICAL_SKILL', surface=doc.canonical_text,
                normalization_method='EXACT', concept_id='fixture-skill',
                evidence=Evidence(document_id=document_id, text=doc.canonical_text, start=0, end=len(doc.canonical_text)))],
            requirement_atoms=[RequirementAtom(id='fixture', category='technical', mention_ids=['target'], evidence=[
                Evidence(document_id=document_id, text=doc.canonical_text, start=0, end=len(doc.canonical_text))])],
            requirement_clauses=[RequirementClause(id='fixture', requiredness='REQUIRED',
                expression=RequirementExpression(type='ATOM', atom_id='fixture'), evidence=[
                    Evidence(document_id=document_id, text=doc.canonical_text, start=0, end=len(doc.canonical_text))])],
            review_items=[ReviewItem(id='review', message='Confirm', mandatory=True)]))


async def setup(tmp_path):
    repo = MemoryRepository()
    company = await repo.insert(Company(name='Company'))
    actor = Actor(str(PydanticObjectId()), 'RECRUITER', str(company.id))
    service = JobWorkflowService(repo, Runtime(), LocalDocumentStorage(tmp_path / 'uploads'))
    job = await service.create(actor, JobCreate(title='Backend'))
    version = await service.create_version(actor, job.id, 't1', raw_text='Python')
    return service, repo, actor, job, version


async def reviewed(service, actor, job, version):
    await service.extract(version.id)
    _, current = await service.version(actor, job.id, version.version_number)
    patch = InterpretationPatch(mentions=current.mentions, requirement_atoms=current.requirement_atoms,
        requirement_clauses=current.requirement_clauses, requirement_tree=current.requirement_tree,
        review_items=[item.model_copy(update={'resolved': True}) for item in current.review_items])
    patched = await service.patch(actor, job.id, version.version_number, patch, expected_revision=current.content_revision)
    return await service.confirm(actor, job.id, version.version_number, expected_revision=patched.content_revision)


def test_full_job_lifecycle_review_publish_close_soft_delete(tmp_path):
    async def run():
        service, repo, actor, job, version = await setup(tmp_path)
        assert job.active_version_id is None and version.status == 'DRAFT'
        await service.extract(version.id)
        assert (await repo.get(JobVersion, version.id)).status == 'NEEDS_REVIEW'
        with pytest.raises(WorkflowError, match='Mandatory'):
            await service.confirm(actor, job.id, 1, expected_revision=0)
        await reviewed(service, actor, job, version)
        published = await service.publish(actor, job.id, 1)
        assert published.status == 'PUBLISHED'
        assert (await repo.get(Job, job.id)).active_version_id == version.id
        await service.close(actor, job.id)
        assert (await service.job(actor, job.id)).status == 'CLOSED'
        await service.delete(actor, job.id)
        assert await repo.get(JobVersion, version.id) is not None
        with pytest.raises(WorkflowError):
            await service.job(actor, job.id)
    asyncio.run(run())


def test_publish_action_acknowledges_general_review_without_checkbox(tmp_path):
    async def run():
        service, repo, actor, job, version = await setup(tmp_path)
        await service.extract(version.id)
        current = await repo.get(JobVersion, version.id)
        await repo.transition(current, {'status': 'NEEDS_REVIEW'}, {'review_items': [ReviewItem(id='general',
            message='RECRUITER_CONFIRMATION_REQUIRED: Review JD', mandatory=True)]})
        confirmed = await service.confirm(actor, job.id, 1, expected_revision=0)
        assert confirmed.review_items[0].resolved
        assert str(confirmed.confirmed_by) == actor.id
        assert (await service.publish(actor, job.id, 1)).status == 'PUBLISHED'
    asyncio.run(run())


@pytest.mark.parametrize('status', ['DRAFT', 'NEEDS_REVIEW', 'SUPERSEDED'])
def test_publish_rejects_unconfirmed_states(tmp_path, status):
    async def run():
        service, repo, actor, job, version = await setup(tmp_path)
        await repo.transition(version, {'status': 'DRAFT'}, {'status': status})
        with pytest.raises(WorkflowError) as error:
            await service.publish(actor, job.id, 1)
        assert error.value.code == 'CONFIRMATION_REQUIRED'
    asyncio.run(run())


def test_publish_new_version_supersedes_preserves_content_and_slug(tmp_path):
    async def run():
        service, repo, actor, job, v1 = await setup(tmp_path)
        await reviewed(service, actor, job, v1)
        await service.publish(actor, job.id, 1)
        old = await repo.get(JobVersion, v1.id)
        v2 = await service.create_version(actor, job.id, 't1', raw_text='Java')
        await reviewed(service, actor, job, v2)
        await service.publish(actor, job.id, 2)
        after = await repo.get(JobVersion, v1.id)
        assert after.status == 'SUPERSEDED'
        assert after.model_dump(exclude={'status'}) == old.model_dump(exclude={'status'})
        assert (await repo.get(Job, job.id)).public_slug == job.public_slug
        assert (await repo.get(Job, job.id)).active_version_id == v2.id
    asyncio.run(run())


def test_published_interpretation_cannot_be_patched(tmp_path):
    async def run():
        service, repo, actor, job, version = await setup(tmp_path)
        await reviewed(service, actor, job, version)
        await service.publish(actor, job.id, 1)
        with pytest.raises(WorkflowError, match='immutable'):
            await service.patch(actor, job.id, 1, InterpretationPatch(mentions=[], requirement_atoms=[], requirement_clauses=[], review_items=[]), expected_revision=0)
    asyncio.run(run())


def test_extraction_failure_and_duplicate_dispatch_do_not_overwrite_history(tmp_path):
    async def run():
        service, repo, actor, job, version = await setup(tmp_path)
        def fail(_):
            raise ValueError('private parser traceback')
        service.runtime.parser.parse_text = fail
        await service.extract(version.id)
        assert (await repo.get(JobVersion, version.id)).status == 'EXTRACTION_FAILED'
        before = len(repo.calls)
        await service.extract(version.id)
        assert len(repo.calls) == before
    asyncio.run(run())


def test_taxonomy_upgrade_never_creates_content_version(tmp_path):
    async def run():
        service, repo, actor, job, version = await setup(tmp_path)
        await reviewed(service, actor, job, version)
        await service.publish(actor, job.id, 1)
        new = await service.taxonomy_upgrade(actor, job.id, 't2')
        assert new['job_version_id'] == str(version.id) and new['taxonomy_version'] == 't2'
        assert len(await repo.find(JobVersion, {'job_id': job.id})) == 1
        assert (await repo.get(Job, job.id)).active_version_id == version.id
        assert (await repo.get(JobVersion, version.id)).taxonomy_version == 't1'
    asyncio.run(run())


def test_published_index_is_partial_unique():
    index = next(i.document for i in JobVersion.Settings.indexes if i.document['name'] == 'uq_published_job_version')
    assert index['unique'] is True
    assert index['partialFilterExpression'] == {'status': 'PUBLISHED'}


@pytest.mark.parametrize('status', ['DRAFT','NEEDS_REVIEW','CONFIRMED','SUPERSEDED','EXTRACTION_FAILED'])
def test_delete_version_hides_it_and_keeps_historical_identity(tmp_path,status):
    async def run():
        service,repo,actor,job,version=await setup(tmp_path)
        current=await repo.transition(version, {'status':'DRAFT'}, {'status':status})
        deleted=await service.delete_version(actor,job.id,version.version_number)
        assert deleted.deleted_at is not None
        assert await service.versions(actor,job.id) == []
        with pytest.raises(WorkflowError) as error:
            await service.version(actor,job.id,version.version_number)
        assert error.value.status_code == 404
        assert (await repo.get(JobVersion,version.id)).raw_jd_text == version.raw_jd_text
        assert (await service.create_version(actor,job.id,'t1',raw_text='Java')).version_number == 2
        await service.extract(deleted.id)
        assert (await repo.get(JobVersion,deleted.id)).deleted_at == deleted.deleted_at
    asyncio.run(run())


@pytest.mark.parametrize('status,active', [('PUBLISHED',False),('EXTRACTING',False),('DRAFT',True)])
def test_delete_active_or_processing_version_is_rejected(tmp_path,status,active):
    async def run():
        service,repo,actor,job,version=await setup(tmp_path)
        await repo.transition(version,{'status':'DRAFT'},{'status':status})
        if active: await repo.transition(job,{'active_version_id':None},{'active_version_id':version.id})
        with pytest.raises(WorkflowError): await service.delete_version(actor,job.id,1)
        assert (await repo.get(JobVersion,version.id)).deleted_at is None
    asyncio.run(run())


def test_delete_version_is_company_scoped(tmp_path):
    async def run():
        service,repo,actor,job,version=await setup(tmp_path)
        outsider=Actor(actor.id,'RECRUITER',str(PydanticObjectId()))
        with pytest.raises(WorkflowError) as error: await service.delete_version(outsider,job.id,1)
        assert error.value.status_code == 403
        assert (await repo.get(JobVersion,version.id)).deleted_at is None
    asyncio.run(run())

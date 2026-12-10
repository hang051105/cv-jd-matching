import asyncio
from types import SimpleNamespace

import pytest

from app.domain.candidate import CVExtractionResult
from app.services.cv_extractor.structure import EXTRACTOR_VERSION
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import CVExtraction
from app.models.document import StoredDocument
from app.models.job import Job, JobVersion
from .test_application_processing import setup, submit

pytestmark = pytest.mark.usefixtures('offline_documents')


async def upgraded(e):
    old = await e.repo.get(JobVersion, e.version.id)
    new = await e.repo.insert(JobVersion(**(old.model_dump(exclude={'id'}) | {
        'version_number': 2, 'taxonomy_version': 't2', 'status': 'PUBLISHED'})))
    await e.repo.transition(old, {}, {'status': 'SUPERSEDED'})
    await e.repo.transition(e.job, {}, {'active_version_id': new.id, 'ranking_ready': False})
    return new


def test_only_current_cv_reextracted_originals_retained_and_ranking_rebuilt(tmp_path):
    async def run():
        e = await setup(tmp_path)
        first = await submit(e)
        await e.processor.process(first.id)
        second = await submit(e)
        await e.processor.process(second.id)
        first_before = await e.repo.get(ApplicationSubmission, first.id)
        current_before = await e.repo.get(ApplicationSubmission, second.id)
        old_extraction = await e.repo.get(CVExtraction, current_before.cv_extraction_id)
        old_result = await e.matching.get_active_matching_result(second.id, e.version.id)
        calls = []
        async def extractor(version):
            assert version == 't2'
            def extract(parsed, document_id):
                calls.append(document_id)
                assert parsed.canonical_text == 'CV'
                return CVExtractionResult(document_id=document_id, taxonomy_version=version, extractor_version=EXTRACTOR_VERSION)
            return SimpleNamespace(extract=extract)
        e.processor.runtime.cv_extractor = extractor
        target = await upgraded(e)
        await e.processor.rematch_job(e.job.id, target.id)
        assert calls == [str(second.cv_document_id)]
        assert (await e.repo.get(ApplicationSubmission, first.id)) == first_before
        assert await e.repo.get(CVExtraction, old_extraction.id) == old_extraction
        assert await e.matching.get_active_matching_result(second.id, e.version.id) == old_result
        app = await e.repo.get(Application, second.application_id)
        assert app.current_submission_id == second.id
        current = await e.repo.get(ApplicationSubmission, second.id)
        assert current.cv_extraction_id != current_before.cv_extraction_id
        result = await e.matching.get_active_matching_result(second.id, target.id)
        assert result.taxonomy_version == 't2' and result.cv_extraction_id == current.cv_extraction_id
        assert (await e.repo.get(Job, e.job.id)).ranking_ready
        await e.processor.rematch_job(e.job.id, target.id)
        assert len(calls) == 1  # duplicate dispatch reuses successful snapshot
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['missing_canonical', 'extractor_unavailable', 'wrong_version'])
def test_upgrade_failure_never_ranks_old_snapshot(tmp_path, failure):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        await e.processor.process(sub.id)
        before = await e.repo.get(ApplicationSubmission, sub.id)
        target = await upgraded(e)
        if failure == 'missing_canonical':
            doc = await e.repo.get(StoredDocument, sub.cv_document_id)
            await e.repo.transition(doc, {}, {'canonical_text': None, 'parsing_method': None})
        elif failure == 'extractor_unavailable':
            async def fail(version):
                raise RuntimeError('extractor unavailable')
            e.processor.runtime.cv_extractor = fail
        # default synthetic extractor returns t1, which must be rejected for t2.
        await e.processor.rematch_job(e.job.id, target.id)
        assert await e.repo.get(ApplicationSubmission, sub.id) == before
        job = await e.repo.get(Job, e.job.id)
        assert job.ranking_ready and job.workflow_token is None
        app = await e.repo.get(Application, sub.application_id)
        assert app.result_error is not None  # candidate failure is not a global outage
        assert await e.matching.get_active_matching_result(sub.id, target.id) is None
        assert await e.matching.get_active_matching_result(sub.id, e.version.id) is not None
    asyncio.run(run())


def test_new_job_default_is_explicit_and_existing_pin_unchanged(tmp_path):
    from .test_job_lifecycle import setup as jobs_setup
    async def run():
        service, repo, actor, job, old = await jobs_setup(tmp_path)
        async def default():
            return 't2'
        service.runtime.default_taxonomy_version = default
        new = await service.create_version(actor, job.id, raw_text='JD')
        assert new.taxonomy_version == 't2'
        assert (await repo.get(JobVersion, old.id)).taxonomy_version == 't1'
    asyncio.run(run())


def test_same_taxonomy_refreshes_stale_extractor_without_overwriting_snapshot(tmp_path):
    from app.services.cv_extractor.structure import EXTRACTOR_VERSION
    async def run():
        e=await setup(tmp_path);sub=await submit(e);await e.processor.process(sub.id)
        current=await e.repo.get(ApplicationSubmission,sub.id)
        app=await e.repo.get(Application,sub.application_id)
        original=await e.repo.get(CVExtraction,current.cv_extraction_id)
        original=await e.repo.insert(original.model_copy(update={'id':None,'extractor_version':'legacy'}))
        current=await e.repo.transition(current,{}, {'cv_extraction_id':original.id})
        calls=[]
        async def extractor(version):
            def extract(parsed,document_id):
                calls.append(document_id)
                return CVExtractionResult(document_id=document_id,taxonomy_version=version,extractor_version=EXTRACTOR_VERSION)
            return SimpleNamespace(extract=extract)
        e.processor.runtime.cv_extractor=extractor
        fresh=await e.processor.compatible_extraction(app,current,e.version,original)
        assert fresh.id!=original.id
        assert fresh.extractor_version==EXTRACTOR_VERSION
        assert await e.repo.get(CVExtraction,original.id)==original
        assert (await e.repo.get(ApplicationSubmission,current.id)).cv_extraction_id==original.id
        assert await e.processor.compatible_extraction(app,current,e.version,fresh)==fresh
        assert len(calls)==1
    asyncio.run(run())

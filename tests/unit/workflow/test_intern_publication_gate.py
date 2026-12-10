"""JD-N04/N07: supported intern scope can publish; exemption-only draft cannot."""
import asyncio
import pytest
from app.core.exceptions import WorkflowError
from app.models.job import Job
from app.services.document_parser import DocumentParserService
from app.services.jd_extractor import JDExtractor
from app.schemas.workflow import InterpretationPatch
from tests.unit.test_taxonomy_normalization import load, concept
from tests.unit.workflow.test_job_lifecycle import setup

pytestmark=pytest.mark.usefixtures('offline_documents')


@pytest.mark.parametrize('preferred',[False,True])
def test_intern_exemption_draft_listing_and_publication_gate(tmp_path,preferred):
    taxonomy=load([concept('Python',kind='TECHNICAL_SKILL')])
    async def run():
        service,repo,actor,job,_=await setup(tmp_path)
        await repo.transition(job,{}, {'title':'Backend Developer Intern'})
        service.runtime.parser=DocumentParserService()
        async def pinned(version):return taxonomy
        async def extractor(version):return JDExtractor(taxonomy)
        service.runtime.taxonomy=pinned;service.runtime.jd_extractor=extractor
        source='Không yêu cầu kinh nghiệm'+('\nBiết Python là lợi thế' if preferred else '')
        preview=await service.preview(actor,taxonomy.version,raw_text=source,
            title='Backend Developer Intern',input_context='REQUIREMENTS')
        edited=InterpretationPatch.model_validate({k:preview[k] for k in InterpretationPatch.model_fields})
        for item in edited.review_items:item.resolved=True
        version=await service.save_preview(actor,job.id,taxonomy.version,edited,raw_text=source,
            title='Backend Developer Intern',input_context='REQUIREMENTS')
        assert any(str(row['id'])==str(version.id) for row in await service.versions(actor,job.id))
        if preferred:
            assert any(c.requiredness=='PREFERRED' for c in version.requirement_clauses)
            confirmed=await service.confirm(actor,job.id,version.version_number,expected_revision=version.content_revision)
            published=await service.publish(actor,job.id,confirmed.version_number)
            assert published.status=='PUBLISHED'
        else:
            assert not version.requirement_atoms and version.requirement_tree is None
            with pytest.raises(WorkflowError) as error:
                await service.confirm(actor,job.id,version.version_number,expected_revision=version.content_revision)
            assert error.value.code=='NO_POSITIVE_SCORING_CRITERIA'
    asyncio.run(run())

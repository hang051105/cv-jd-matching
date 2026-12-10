"""JD-M06 and unsupported duration: original source survives preview/save/gate."""
import asyncio
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.document_parser import DocumentParserService
from app.schemas.workflow import InterpretationPatch
from app.models.document import StoredDocument
from app.core.exceptions import WorkflowError
from tests.unit.workflow.test_job_lifecycle import setup
from tests.unit.test_taxonomy_normalization import load, concept

pytestmark=pytest.mark.usefixtures('offline_documents')


def test_requirements_context_persisted_without_text_prefix_and_draft_unblocked(tmp_path):
    taxonomy=load([concept('Python',kind='TECHNICAL_SKILL')])
    async def run():
        service,repo,actor,job,_=await setup(tmp_path)
        service.runtime.parser=DocumentParserService()
        async def pinned(version):
            assert version==taxonomy.version
            return taxonomy
        async def extractor(version):
            return JDExtractor(await pinned(version))
        service.runtime.taxonomy=pinned;service.runtime.jd_extractor=extractor
        source='3 năm Python\nBenefits\nLương: 15 triệu'
        auto=await service.preview(actor,taxonomy.version,raw_text=source)
        explicit=await service.preview(actor,taxonomy.version,raw_text=source,input_context='REQUIREMENTS')
        assert all(c['requiredness']=='INFORMATIONAL' for c in auto['requirement_clauses'])
        assert explicit['requirement_clauses'][0]['requiredness']=='REQUIRED'
        assert not any(c['requiredness'] in ('REQUIRED','PREFERRED') and any('Lương' in e['text'] for e in c['evidence'])
            for c in explicit['requirement_clauses'])
        assert any(r['message'].startswith('NON_SCORING_METADATA:') and r['details']['requiredness']=='INFORMATIONAL'
            for r in explicit['review_items'])
        interpretation=InterpretationPatch.model_validate({k:explicit[k] for k in InterpretationPatch.model_fields})
        version=await service.save_preview(actor,job.id,taxonomy.version,interpretation,
            raw_text=source,input_context='REQUIREMENTS')
        assert version.input_context=='REQUIREMENTS'
        document=await repo.get(StoredDocument,version.source_document_id)
        assert document.canonical_text==source and version.raw_jd_text==source
        assert all(source[e.start:e.end]==e.text for a in version.requirement_atoms for e in a.evidence)
        for item in version.review_items:item.resolved=True
        from app.services.jobs.review_validation import validate_interpretation
        validate_interpretation(version,document.id,document.canonical_text,ready=True)
        assert any(a.skill_duration and a.skill_duration.value==3 for a in version.requirement_atoms)
    asyncio.run(run())


@pytest.mark.parametrize('multipart',[False,True])
def test_http_context_forwarded_for_text_and_file(tmp_path,multipart):
    from tests.unit.workflow.test_api_workflows import fixture, PDF
    e,client=fixture(tmp_path)
    calls=[]
    async def preview(actor,taxonomy_version=None,**kwargs):
        calls.append(kwargs);return {'context':kwargs['input_context']}
    client.app.state.services.jobs.preview=preview
    headers={'Authorization':'Bearer recruiter'}
    with client:
        if multipart:
            response=client.post('/jobs/preview',headers=headers,data={'input_context':'REQUIREMENTS'},
                files={'file':('jd.pdf',PDF,'application/pdf')})
        else:
            response=client.post('/jobs/preview',headers=headers,
                json={'raw_jd_text':'Python','input_context':'REQUIREMENTS'})
        assert response.status_code==200 and calls[0]['input_context']=='REQUIREMENTS'
        invalid=client.post('/jobs/preview',headers=headers,
            json={'raw_jd_text':'Python','input_context':'FULL_REQUIRED'})
        assert invalid.status_code==422

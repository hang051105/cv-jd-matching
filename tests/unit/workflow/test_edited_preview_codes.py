import asyncio
from hashlib import sha256
from pathlib import Path

import pytest

from app.core.exceptions import WorkflowError
from app.domain.requirement import Requiredness
from app.models.job import JobVersion
from app.models.document import StoredDocument
from app.schemas.workflow import InterpretationPatch
from app.services.workflow.identifiers import readable_code
from app.services.workflow.storage import LocalDocumentStorage
from .test_job_lifecycle import setup
from .test_workflow_foundations import interpretation

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_save_edited_preview_rebinds_evidence_without_second_extraction(tmp_path):
    async def run():
        service, repo, actor, job, _ = await setup(tmp_path)
        value = interpretation().model_dump(mode='json')
        preview_id = sha256(b'Python').hexdigest()[:24]
        def replace(data):
            if isinstance(data,dict): return {k:replace(v) for k,v in data.items()}
            if isinstance(data,list): return [replace(v) for v in data]
            return preview_id if data == 'jd' else data
        edited = InterpretationPatch.model_validate(replace(value))
        edited.requirement_clauses[0].requiredness = Requiredness.PREFERRED
        saved = await service.save_preview(actor, job.id, 't1', edited, raw_text='Python')
        assert saved.status == 'NEEDS_REVIEW'
        assert saved.requirement_clauses[0].requiredness == 'PREFERRED'
        assert saved.mentions[0].evidence.document_id == str(saved.source_document_id)
        assert saved.requirement_atoms[0].evidence[0].text == 'Python'
        document = await repo.get(StoredDocument, saved.source_document_id)
        assert document.canonical_text == 'Python'
        assert saved.version_number == 2
        edited.mentions[0].evidence.text = 'Invalid'
        with pytest.raises(WorkflowError):
            await service.save_preview(actor, job.id, 't1', edited, raw_text='Python')
        assert len(await repo.find(JobVersion, {'job_id':job.id})) == 2
    asyncio.run(run())


def test_readable_codes_and_file_paths(tmp_path):
    code = readable_code('HS','Kỹ sư Backend / ../../')
    assert code.startswith('HS-ky-su-backend-')
    assert '..' not in code and '/' not in code
    path, _ = LocalDocumentStorage(tmp_path).save(b'%PDF-1.4 test', cv=True, display_code=code)
    assert Path(path).name == 'CV-' + code + '.pdf'
    with pytest.raises(FileExistsError):
        LocalDocumentStorage(tmp_path).save(b'%PDF-1.4 test', cv=True, display_code=code)
    with pytest.raises(WorkflowError):
        LocalDocumentStorage(tmp_path).save(b'%PDF-1.4 test', cv=True, display_code='../escape')

def test_title_metadata_survives_preview_save_and_validation(tmp_path):
    async def run():
        from app.services.jd_extractor import JDExtractor
        from app.services.jobs.review_validation import validate_interpretation
        service, repo, actor, job, _ = await setup(tmp_path)
        from app.services.taxonomy_service import TaxonomyService
        class TaxonomyRepo:
            async def get_version(self, version): return dict(version=version,status='PUBLISHED',runtime_hash='test')
            async def verify(self, metadata): return []
        taxonomy = TaxonomyService(TaxonomyRepo())
        await taxonomy.refresh('t1')
        async def extractor(version):
            return JDExtractor(taxonomy, automatic=True)
        service.runtime.jd_extractor = extractor
        text = 'Yêu cầu\nTừ 03 - 08 năm kinh nghiệm\nCó khả năng viết và tối ưu Prompt theo yêu cầu nghiệp vụ.'
        preview = await service.preview(actor, 't1', raw_text=text, title=job.title)
        edited = InterpretationPatch.model_validate({key: preview[key] for key in InterpretationPatch.model_fields})
        saved = await service.save_preview(actor, job.id, 't1', edited, raw_text=text, title=job.title)
        doc = await repo.get(StoredDocument, saved.source_document_id)
        validate_interpretation(saved, doc.id, doc.canonical_text)
        assert doc.canonical_text.startswith(text)
        assert doc.blocks[-1].section == 'job_title'
        role = next(m for m in saved.mentions if m.entity_type == 'ROLE')
        assert role.surface == job.title
        duration = next(a.experience_constraint for a in saved.requirement_atoms if a.experience_constraint)
        assert duration.role_mention_id == role.id
        assert duration.duration.value == 3 and duration.duration.upper_value == 8
        active_ids = set()
        def visit(node):
            if node.type == 'ATOM': active_ids.add(node.atom_id)
            for child in node.children: visit(child)
        for clause in saved.requirement_clauses: visit(clause.expression)
        assert any(a.id in active_ids and any(m.id in a.mention_ids and 'Prompt' in m.surface for m in saved.mentions) for a in saved.requirement_atoms)
    asyncio.run(run())

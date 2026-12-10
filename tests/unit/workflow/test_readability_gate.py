import asyncio
from hashlib import sha256
import pytest
from app.domain.document import ParsedDocument,DocumentType
from app.models.application import Application,ApplicationSubmission
from app.models.matching_result import MatchingResult
from app.services.document_parser.types import ParseResult,PageMetadata
from app.services.document_parser.quality import assess_reading
from tests.unit.workflow.test_application_processing import setup,submit

pytestmark=pytest.mark.usefixtures('offline_documents')


def test_unreadable_cv_is_retained_without_extraction_or_score_and_can_be_resubmitted(tmp_path):
    async def run():
        e=await setup(tmp_path)
        e.processor.runtime.parser.parse_file=lambda data,**kw:ParseResult(
            ParsedDocument(canonical_text='',parsing_method='PDF_LAYOUT',warnings=['OCR_UNAVAILABLE']),
            DocumentType.CV,file_hash=sha256(data).hexdigest())
        sub=await submit(e)
        await e.processor.process(sub.id)
        stored=await e.repo.get(ApplicationSubmission,sub.id)
        assert stored.processing_status=='NEEDS_RESUBMISSION'
        assert stored.processing_error.code=='CV_UNREADABLE'
        assert not e.extraction_calls
        assert not await e.repo.find(MatchingResult,{})
        assert (await e.repo.get(Application,sub.application_id)).current_submission_id is None
        second=await submit(e)
        assert second.application_id==sub.application_id and second.version_number==2
    asyncio.run(run())


def test_quality_detects_unreadable_image_page_even_when_other_page_has_text():
    text='Experience in Python software engineering and application development. '*5
    result=ParseResult(ParsedDocument(canonical_text=text,parsing_method='PDF_LAYOUT'),DocumentType.CV,
        pages=(PageMetadata(1,600,800,1,'PDF_LAYOUT',native_text=text),
               PageMetadata(2,600,800,1,'PDF_LAYOUT',native_text='',has_images=True)))
    assert assess_reading(result).status=='INSUFFICIENT'


def test_successful_ocr_is_a_warning_not_a_confidence_percentage():
    text='Kinh nghiệm phát triển phần mềm với Python và hệ thống cơ sở dữ liệu. '*3
    result=ParseResult(ParsedDocument(canonical_text=text,parsing_method='OCR',warnings=['OCR_APPLIED']),DocumentType.CV,
        pages=(PageMetadata(1,600,800,1,'OCR',ocr_text=text,has_images=True),))
    assert assess_reading(result).status=='WARNING'


def test_tracking_uses_resubmission_message_not_technical_failure():
    from types import SimpleNamespace
    from app.api.public import submission_status
    async def run():
        class Repository:
            async def find(self,*args,**kwargs):
                return [SimpleNamespace(finalization_pending=False,processing_status='NEEDS_RESUBMISSION',receipt_code='HS-TEST')]
        result=await submission_status(SimpleNamespace(token='private-tracking'),SimpleNamespace(apply=SimpleNamespace(repo=Repository())))
        assert result['status']=='NEEDS_RESUBMISSION'
        assert 'Hồ sơ đã được giữ lại' in result['message']
        assert set(result)=={'receipt','status','message'}
    asyncio.run(run())

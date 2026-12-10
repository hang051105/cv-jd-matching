"""PARSE01–04/OPS04: synthetic documents, no uploads or runtime downloads."""
from io import BytesIO
from types import SimpleNamespace
import pytest
import pymupdf as fitz
from docx import Document
from docx.oxml import OxmlElement
from PIL import Image, ImageDraw, ImageFont
from app.services.document_parser import DocumentParserService
from app.services.document_parser.quality import assess_reading
from app.services.document_parser.exceptions import ParserBudgetError
from app.services.document_parser.ocr import PyMuPDFOCRBackend


def raster_pdf(*,logo=False,scan_only=False,pages=1):
    image=Image.new('RGB',(800,900),'white')
    draw=ImageDraw.Draw(image)
    try:
        font=ImageFont.truetype('arial.ttf',36)
    except OSError:
        font=ImageFont.load_default(size=36)
    for i,line in enumerate(['Required skills AWS and Python','Backend Developer experience','SQL Docker cloud services']):
        draw.text((30,60+i*100),line,font=font,fill='black')
    stream=BytesIO();image.save(stream,format='PNG')
    pdf=fitz.open()
    for _ in range(pages):
        page=pdf.new_page(width=600,height=800)
        if not scan_only:
            page.insert_text((30,45),'Native header with more than forty readable characters for regression')
        page.insert_image(fitz.Rect(30,70,70,110) if logo else fitz.Rect(30,130,570,760),stream=stream.getvalue())
    data=pdf.tobytes();pdf.close();return data


@pytest.mark.parametrize('pages,scan_only',[(1,False),(2,False),(1,True)])
def test_parse01_02_substantial_real_raster_is_not_readable_header(pages,scan_only):
    result=DocumentParserService().parse_file(raster_pdf(pages=pages,scan_only=scan_only),document_type='CV')
    assert assess_reading(result).status=='INSUFFICIENT'
    assert 'SIGNIFICANT_RASTER_UNREAD' in result.document.warnings
    if not scan_only:
        assert len(result.pages[0].native_text)>40
        assert 'Native header' in result.document.canonical_text
    assert 'AWS' not in result.document.canonical_text


def test_parse02_native_with_small_logo_never_invokes_ocr():
    class Forbidden:
        def extract_blocks(self,page):
            pytest.fail('Small logo does not warrant OCR')
    result=DocumentParserService(ocr_backend=Forbidden()).parse_file(raster_pdf(logo=True),document_type='CV')
    assert assess_reading(result).status!='INSUFFICIENT'
    assert 'SIGNIFICANT_RASTER_UNREAD' not in result.document.warnings


def test_parse01_ocr_failure_keeps_header_but_blocks_scoring():
    class Failing:
        def extract_blocks(self,page):
            raise RuntimeError('synthetic OCR unavailable')
    result=DocumentParserService(ocr_backend=Failing()).parse_file(raster_pdf(),document_type='CV')
    assert 'OCR_UNAVAILABLE' in result.document.warnings
    assert assess_reading(result).status=='INSUFFICIENT'
    assert 'Native header' in result.document.canonical_text


def test_hybrid_ocr_supplements_native_regions_without_replacing_native():
    class OCR:
        def extract_blocks(self, page):
            return [
                (29, 30, 550, 55, 'Corrupted header ' * 20 + '\n', 0, 0),
                (30, 170, 320, 190, 'Required skills AWS and Python\n', 1, 0),
            ]

    result = DocumentParserService(ocr_backend=OCR()).parse_file(raster_pdf(), document_type='CV')
    assert result.document.canonical_text.startswith('Native header')
    assert 'Required skills AWS and Python' in result.document.canonical_text
    assert 'Corrupted header' not in result.document.canonical_text
    assert 'OCR_APPLIED' in result.document.warnings
    for block in result.document.blocks:
        assert result.document.canonical_text[block.start:block.end] == block.text


@pytest.mark.usefixtures('offline_documents')
@pytest.mark.parametrize('logo,expected_calls,expected_state',[(False,0,'NEEDS_RESUBMISSION'),(True,1,'PROCESSED')])
def test_parse01_pipeline_gate_prevents_header_only_extraction(tmp_path,monkeypatch,logo,expected_calls,expected_state):
    import asyncio
    from hashlib import sha256
    from app.models.application import ApplicationSubmission
    from app.models.document import StoredDocument
    from tests.unit.workflow.test_application_processing import setup,submit
    async def run():
        e=await setup(tmp_path);sub=await submit(e)
        data=raster_pdf(logo=logo)
        doc=await e.repo.get(StoredDocument,sub.cv_document_id)
        await e.repo.transition(doc,{}, {'file_hash':sha256(data).hexdigest()})
        monkeypatch.setattr(e.processor.storage,'read',lambda path:data)
        e.processor.runtime.parser=DocumentParserService()
        await e.processor.process(sub.id)
        current=await e.repo.get(ApplicationSubmission,sub.id)
        assert current.processing_status==expected_state
        assert len(e.extraction_calls)==expected_calls
        assert e.pipeline.matches==expected_calls
    asyncio.run(run())


def test_parse01_real_local_ocr_when_available_without_downloads():
    result=DocumentParserService(ocr_backend=PyMuPDFOCRBackend(language='eng',dpi=150)).parse_file(raster_pdf(),document_type='CV')
    if 'OCR_UNAVAILABLE' in result.document.warnings:
        pytest.skip('NOT_VERIFIED: local OCR/Tesseract language runtime unavailable')
    assert 'OCR_APPLIED' in result.document.warnings
    assert 'AWS' in result.document.canonical_text
    assert result.pages[0].native_text and result.pages[0].ocr_text
    assert assess_reading(result).status!='INSUFFICIENT'


@pytest.mark.parametrize('independent_header',[False,True])
def test_parse03_supported_stories_dedup_offsets_and_textbox_omission(independent_header):
    doc=Document();doc.add_paragraph('Body Python requirement')
    doc.sections[0].header.paragraphs[0].text='Header AWS requirement'
    doc.sections[0].footer.paragraphs[0].text='Footer SQL requirement'
    section=doc.add_section()  # linked or copied header: each source story once.
    if independent_header:
        section.header.is_linked_to_previous=False
        section.header.paragraphs[0].text='Header AWS requirement'
    pict=OxmlElement('w:pict');box=OxmlElement('w:txbxContent');p=OxmlElement('w:p');r=OxmlElement('w:r');t=OxmlElement('w:t')
    t.text='Textbox Kubernetes requirement';r.append(t);p.append(r);box.append(p);pict.append(box)
    doc.paragraphs[0]._p.append(pict)
    stream=BytesIO();doc.save(stream)
    result=DocumentParserService().parse_file(stream.getvalue(),document_type='JD')
    text=result.document.canonical_text
    assert text.count('Header AWS requirement')==1
    assert text.count('Footer SQL requirement')==1
    assert 'Body Python requirement' in text
    assert 'DOCX_TEXTBOX_OMITTED' in result.document.warnings
    assert any('word/document.xml' in w for w in result.document.warnings)
    assert any('HEADER:' in b.section for b in result.document.blocks if 'AWS' in b.text)
    assert any(layout.story and 'header' in layout.story.lower() for layout in result.layout)
    for block in result.document.blocks:
        assert text[block.start:block.end]==block.text
    assert result.parser_version=='document-parser-v1.3'


def test_ops04_dimensions_rejected_before_native_or_raster_extraction(monkeypatch):
    pdf=fitz.open();pdf.new_page(width=30000,height=30000);data=pdf.tobytes();pdf.close()
    def forbidden(*args,**kwargs):
        pytest.fail('Text/raster extraction must not run beyond geometry budget')
    monkeypatch.setattr(fitz.Page,'get_text',forbidden)
    with pytest.raises(ParserBudgetError):
        DocumentParserService().parse_file(data,document_type='CV')


def test_ops04_render_and_image_metadata_budgets_precede_backend(monkeypatch):
    class Forbidden:
        dpi=30000
        def extract_blocks(self,page):
            pytest.fail('Pixel budget must fail before backend allocation')
    with pytest.raises(ParserBudgetError):
        DocumentParserService(ocr_backend=Forbidden()).parse_file(raster_pdf(),document_type='CV')
    monkeypatch.setattr(fitz.Page,'get_image_info',lambda self:[{'width':100000,'height':100000,'bbox':(0,0,1,1)}])
    with pytest.raises(ParserBudgetError):
        DocumentParserService().parse_file(raster_pdf(),document_type='CV')


def test_ops04_document_raster_budget_stops_before_second_backend(monkeypatch):
    from app.services.document_parser import pdf_parser
    monkeypatch.setattr(pdf_parser,'MAX_DOCUMENT_RENDER_PIXELS',700000)
    class RoutingOnly:
        dpi=72
        calls=0
        def extract_blocks(self,page):
            self.calls+=1
            return [(0,0,300,100,'Routing-only synthetic recovered content '*10,0,0)]
    backend=RoutingOnly()
    with pytest.raises(ParserBudgetError):
        DocumentParserService(ocr_backend=backend).parse_file(raster_pdf(pages=2),document_type='CV')
    assert backend.calls==1  # Routing/allocation guard, not OCR accuracy evidence.


@pytest.mark.parametrize('budget',[('MAX_SOURCE_BLOCKS',1),('MAX_TEXT_CHARACTERS',5)])
def test_ops04_text_and_blocks_budget_before_assembly(monkeypatch,budget):
    from app.services.document_parser import limits
    monkeypatch.setattr(limits,*budget)
    doc=Document();doc.add_paragraph('First source paragraph');doc.add_paragraph('Second source paragraph')
    stream=BytesIO();doc.save(stream)
    with pytest.raises(ParserBudgetError):
        DocumentParserService().parse_file(stream.getvalue(),document_type='JD')

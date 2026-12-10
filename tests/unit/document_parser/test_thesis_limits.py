from io import BytesIO
from types import SimpleNamespace

import pytest
import pymupdf
from docx import Document

from app.services.document_parser.service import DocumentParserService
from app.services.document_parser.exceptions import DocumentParserError


def test_oversized_binary_rejected_before_open():
    with pytest.raises(DocumentParserError) as error:
        DocumentParserService().parse_file(b'%PDF-' + b'x' * (10 * 1024 * 1024), document_type='CV')
    assert error.value.code == 'UPLOAD_TOO_LARGE'


def test_pdf_page_limit_checked_before_extraction(monkeypatch):
    pdf = pymupdf.open()
    for _ in range(101):
        pdf.new_page(width=72, height=72)
    data = pdf.tobytes()
    pdf.close()
    def forbidden(*args, **kwargs):
        pytest.fail('No page extraction should occur above the page limit')
    monkeypatch.setattr(pymupdf.Document, 'load_page', forbidden)
    with pytest.raises(DocumentParserError) as error:
        DocumentParserService().parse_file(data, document_type='JD')
    assert error.value.code == 'PDF_PAGE_LIMIT_EXCEEDED'


@pytest.mark.parametrize('count,size,code', [(2001,1,'DOCX_ENTRY_LIMIT_EXCEEDED'),(2,26*1024*1024,'DOCX_UNCOMPRESSED_LIMIT_EXCEEDED')])
def test_docx_metadata_guard_before_decompression(monkeypatch,count,size,code):
    from zipfile import ZipFile
    stream=BytesIO()
    Document().save(stream)
    monkeypatch.setattr(ZipFile,'infolist',lambda self:[SimpleNamespace(file_size=size,flag_bits=0) for _ in range(count)])
    with pytest.raises(DocumentParserError) as error:
        DocumentParserService().parse_file(stream.getvalue(),document_type='JD')
    assert error.value.code == code


def test_normal_pdf_docx_and_invalid_document():
    pdf=pymupdf.open();page=pdf.new_page();page.insert_text((72,72),'Normal small test PDF document')
    data=pdf.tobytes();pdf.close()
    parser=DocumentParserService()
    assert 'Normal small' in parser.parse_file(data,document_type='CV').document.canonical_text
    doc=Document();doc.add_paragraph('Normal small DOCX');stream=BytesIO();doc.save(stream)
    assert 'Normal small' in parser.parse_file(stream.getvalue(),document_type='JD').document.canonical_text
    with pytest.raises(DocumentParserError):parser.parse_file(b'invalid',document_type='JD')

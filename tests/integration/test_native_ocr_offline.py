"""Actual eng+vie OCR in preinstalled Docker runtime; no semantic provider."""
import os,sys
import pytest
pytestmark=pytest.mark.skipif(os.getenv('RUN_NATIVE_OCR_INTEGRATION')!='1',reason='Explicit native OCR runtime required')

def test_raster_pdf_uses_real_ocr_without_models():
 from scripts.real_runtime_smoke import pdf_bytes,ocr_discovery
 from app.services.document_parser.isolated import IsolatedDocumentParser
 discovery=ocr_discovery();assert discovery['tessdata'],'Both eng and vie must be installed'
 parser=IsolatedDocumentParser(timeout_seconds=60,ocr_enabled=True,tessdata=discovery['tessdata'])
 raw=pdf_bytes('Python SQL Power BI\nSoftware engineering data analysis experience.',raster=True)
 r=parser.parse_file(raw,document_type='CV',original_filename='synthetic-ocr.pdf')
 assert 'Python' in r.document.canonical_text and 'SQL' in r.document.canonical_text
 assert r.document.parsing_method.value=='OCR'

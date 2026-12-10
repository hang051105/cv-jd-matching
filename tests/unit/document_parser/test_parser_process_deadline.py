"""Real subprocess regressions; no simulated coroutine cancellation."""
import sys
import io

import fitz
import pytest

from app.services.document_parser.isolated import IsolatedDocumentParser
from app.services.document_parser.service import DocumentParserService
from app.services.document_parser.exceptions import (
    ParserTimeoutError, ParserCapacityError, UnsupportedFormatError, ParserWorkerError,
)


def pdf():
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((50, 70), 'Python developer with project delivery experience')
        return document.tobytes()


def test_real_worker_preserves_document_hash_layout_and_errors():
    data = pdf()
    parser = IsolatedDocumentParser(timeout_seconds=20, max_processes=1)
    expected = DocumentParserService().parse_file(data, document_type='CV', original_filename='sample.pdf')
    actual = parser.parse_file(data, document_type='CV', original_filename='sample.pdf')
    assert actual == expected
    with pytest.raises(UnsupportedFormatError):
        parser.parse_file(b'not a document', document_type='CV')
    assert parser.parse_file(data, document_type='CV').file_hash == expected.file_hash


def test_real_docx_worker_preserves_stories_and_source_provenance():
    from docx import Document
    document = Document()
    document.add_paragraph('Python and Docker experience required')
    document.sections[0].header.paragraphs[0].text = 'Synthetic JD header'
    stream = io.BytesIO()
    document.save(stream)
    data = stream.getvalue()
    kwargs = {'document_type': 'JD', 'original_filename': 'synthetic.docx'}
    assert IsolatedDocumentParser(timeout_seconds=20).parse_file(data, **kwargs) == DocumentParserService().parse_file(data, **kwargs)


def test_real_blocked_process_is_reaped_then_same_slot_parses(monkeypatch):
    parser = IsolatedDocumentParser(timeout_seconds=.5, max_processes=1)
    real_command = parser._worker_command
    processes = []
    real_spawn = parser._spawn
    def capture():
        process = real_spawn()
        processes.append(process)
        return process
    monkeypatch.setattr(parser, '_spawn', capture)
    monkeypatch.setattr(parser, '_worker_command', lambda: [sys.executable, '-B', '-c', 'import time; time.sleep(30)'])
    with pytest.raises(ParserTimeoutError):
        parser.parse_file(pdf(), document_type='CV')
    assert len(processes) == 1 and processes[0].poll() is not None
    monkeypatch.setattr(parser, '_worker_command', real_command)
    parser.timeout_seconds = 20
    assert parser.parse_file(pdf(), document_type='CV').document.canonical_text


def test_capacity_deadline_does_not_spawn_or_release_someone_elses_slot(monkeypatch):
    parser = IsolatedDocumentParser(timeout_seconds=.05, max_processes=1)
    assert parser._slots.acquire(blocking=False)
    monkeypatch.setattr(parser, '_spawn', lambda: pytest.fail('capacity must be acquired before spawn'))
    try:
        with pytest.raises(ParserCapacityError):
            parser.parse_file(pdf(), document_type='CV')
        assert not parser._slots.acquire(blocking=False)
    finally:
        parser._slots.release()


def test_malformed_worker_response_is_safe_and_releases_capacity(monkeypatch):
    parser = IsolatedDocumentParser(timeout_seconds=10, max_processes=1)
    monkeypatch.setattr(parser, '_worker_command', lambda: [sys.executable, '-B', '-c', 'print("invalid")'])
    with pytest.raises(ParserWorkerError, match='Invalid parser worker response'):
        parser.parse_file(pdf(), document_type='CV')
    assert parser._slots.acquire(blocking=False)
    parser._slots.release()

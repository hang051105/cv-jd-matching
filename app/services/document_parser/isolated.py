"""Bound native file parsing by a killable, private one-request process."""
import base64
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

from app.domain.document import DocumentType, ParsedDocument, ParsingMethod
from . import exceptions
from .limits import MAX_UPLOAD_BYTES
from .service import DocumentParserService, _document_type
from .types import BlockLayout, PageMetadata, ParseResult, FileFormat

MAX_REQUEST_BYTES = 20 * 1024 * 1024
MAX_RESPONSE_BYTES = 64 * 1024 * 1024


class IsolatedDocumentParser:
    def __init__(self, *, timeout_seconds=60, max_processes=4, ocr_enabled=False, tessdata=None):
        if timeout_seconds <= 0 or max_processes < 1:
            raise ValueError('Parser deadline and capacity must be positive')
        self.timeout_seconds = timeout_seconds
        self.ocr_enabled = ocr_enabled
        self.tessdata = tessdata
        self._slots = threading.BoundedSemaphore(max_processes)

    def parse_text(self, raw_jd_text, *, document_type=DocumentType.JD):
        return DocumentParserService().parse_text(raw_jd_text, document_type=document_type)

    def _worker_command(self):
        return [sys.executable, '-B', '-m', 'app.services.document_parser.worker']

    def _spawn(self):
        from app.services.process_guard import child_environment
        options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
        return subprocess.Popen(self._worker_command(), cwd=Path(__file__).resolve().parents[3],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=child_environment(), **options)

    @staticmethod
    def _stop(process):
        if process.poll() is None:
            if os.name == 'nt':
                process.kill()
            else:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        process.communicate()  # Reap before returning the capacity slot.

    def parse_file(self, data, *, document_type, original_filename=None, file_format=None):
        kind = _document_type(document_type)
        if not isinstance(data, bytes):
            raise exceptions.InvalidInputError('Uploaded file content must be bytes')
        if not data:
            raise exceptions.EmptyFileError('Uploaded file is empty')
        if len(data) > MAX_UPLOAD_BYTES:
            raise exceptions.UploadTooLargeError('File exceeds 10 MiB')
        if original_filename is not None and (not isinstance(original_filename, str) or len(original_filename) > 512):
            raise exceptions.InvalidInputError('Invalid original filename')
        try:
            fmt = FileFormat(file_format).value if file_format is not None else None
        except (ValueError, TypeError) as exc:
            raise exceptions.UnsupportedFormatError('Expected file_format PDF or DOCX') from exc
        request = json.dumps({'data': base64.b64encode(data).decode('ascii'), 'document_type': kind.value,
            'original_filename': original_filename, 'file_format': fmt, 'ocr_enabled': self.ocr_enabled,
            'tessdata': self.tessdata}).encode()
        if len(request) > MAX_REQUEST_BYTES:
            raise exceptions.ParserBudgetError('Parser request exceeds budget')
        deadline = time.monotonic() + self.timeout_seconds
        if not self._slots.acquire(timeout=self.timeout_seconds):
            raise exceptions.ParserCapacityError('Parser capacity deadline exceeded')
        process = None
        try:
            process = self._spawn()
            try:
                output, _ = process.communicate(request, timeout=max(.001, deadline-time.monotonic()))
            except subprocess.TimeoutExpired as exc:
                self._stop(process)
                raise exceptions.ParserTimeoutError('Native parser exceeded deadline') from exc
            if process.returncode or len(output) > MAX_RESPONSE_BYTES:
                raise exceptions.ParserWorkerError('Parser worker did not complete')
            try:
                payload = json.loads(output)
                if 'error' in payload:
                    error_type = next((value for value in vars(exceptions).values()
                        if isinstance(value, type) and issubclass(value, exceptions.DocumentParserError)
                        and value.code == payload['error']), exceptions.ParserWorkerError)
                    raise error_type('File parsing failed')
                return ParseResult(ParsedDocument.model_validate(payload['document']), kind,
                    file_hash=payload['file_hash'], original_filename=original_filename,
                    layout=tuple(BlockLayout(**{**row, 'bbox': tuple(row['bbox']) if row['bbox'] is not None else None})
                        for row in payload['layout']),
                    pages=tuple(PageMetadata(**{**row, 'parsing_method': ParsingMethod(row['parsing_method']),
                        'warnings': tuple(row['warnings'])}) for row in payload['pages']))
            except exceptions.DocumentParserError:
                raise
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                raise exceptions.ParserWorkerError('Invalid parser worker response') from exc
        except OSError as exc:
            raise exceptions.ParserWorkerError('Parser worker could not start') from exc
        finally:
            if process is not None and process.poll() is None:
                self._stop(process)
            self._slots.release()

"""Private worker protocol; no database, file storage or network access."""
from app.services.process_guard import bind_parent_lifetime
bind_parent_lifetime()

import base64
from dataclasses import asdict
import json
import sys

from .exceptions import DocumentParserError
from .isolated import MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES
from .ocr import PyMuPDFOCRBackend
from .service import DocumentParserService


def main():
    try:
        request = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if len(request) > MAX_REQUEST_BYTES:
            raise ValueError('Request budget exceeded')
        value = json.loads(request)
        parser = DocumentParserService(ocr_backend=PyMuPDFOCRBackend(tessdata=value.get('tessdata')) if value['ocr_enabled'] else None)
        result = parser.parse_file(base64.b64decode(value['data'], validate=True),
            document_type=value['document_type'], original_filename=value['original_filename'],
            file_format=value['file_format'])
        response = {'document': result.document.model_dump(mode='json'), 'file_hash': result.file_hash,
            'layout': [asdict(row) for row in result.layout], 'pages': [asdict(row) for row in result.pages]}
    except DocumentParserError as exc:
        response = {'error': exc.code}
    except Exception:
        response = {'error': 'PARSER_WORKER_FAILED'}
    output = json.dumps(response).encode('utf-8')
    if len(output) > MAX_RESPONSE_BYTES:
        output = b'{"error":"PARSER_BUDGET_EXCEEDED"}'
    sys.stdout.buffer.write(output)


if __name__ == '__main__':
    main()

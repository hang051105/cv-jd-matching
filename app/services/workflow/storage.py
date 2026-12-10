"""Local binary storage. Caller-supplied names are metadata, never paths."""
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from app.core.exceptions import require
from app.services.document_parser.service import binary_sha256
from app.services.document_parser.pdf_parser import has_pdf_signature
from app.services.document_parser.limits import MAX_UPLOAD_BYTES


class LocalDocumentStorage:
    def __init__(self, root, *, legacy_root=None):
        self.root = Path(root).resolve()
        self.legacy_root = PureWindowsPath(legacy_root) if legacy_root else None
        if self.legacy_root and not self.legacy_root.is_absolute():
            raise ValueError('LEGACY_UPLOAD_ROOT must be an absolute Windows directory')

    def save(self, content, *, cv=False, display_code=None):
        require(isinstance(content, bytes) and bool(content), 'EMPTY_FILE', 'File is required.', 422)
        require(len(content) <= MAX_UPLOAD_BYTES, 'UPLOAD_TOO_LARGE', 'File exceeds 10 MiB.', 422)
        pdf = has_pdf_signature(content)
        docx = content.startswith((b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08'))
        require(pdf if cv else pdf or docx, 'INVALID_FILE_TYPE', 'CV must be PDF; JD must be PDF or DOCX.', 422)
        # Deep package/document validation stays in the parser, not the upload route.
        self.root.mkdir(parents=True, exist_ok=True)
        import re
        require(display_code is None or re.fullmatch(r'[A-Za-z0-9-]{1,100}', display_code),
                'INVALID_FILE_NAME', 'Invalid storage name.', 422)
        name = ('CV-' + display_code) if display_code else uuid4().hex
        path = self.root / (name + ('.pdf' if pdf else '.docx'))
        with path.open('xb') as stream:
            stream.write(content)
        return str(path), binary_sha256(content)

    def resolve(self, stored_path):
        require(isinstance(stored_path, (str, Path)), 'FILE_NOT_FOUND', 'Document unavailable.', 404)
        path = Path(stored_path).resolve()
        if self.legacy_root and PureWindowsPath(stored_path).is_absolute():
            old_path = PureWindowsPath(stored_path)
            if old_path.is_relative_to(self.legacy_root):
                parts = old_path.relative_to(self.legacy_root).parts
                require(bool(parts) and all(p not in ('.', '..') and ':' not in p for p in parts),
                        'FILE_NOT_FOUND', 'Document unavailable.', 404)
                path = self.root.joinpath(*parts).resolve()
        require(path.is_relative_to(self.root) and path.is_file(), 'FILE_NOT_FOUND', 'Document unavailable.', 404)
        return path

    def read(self, stored_path):
        path = self.resolve(stored_path)
        require(path.stat().st_size <= MAX_UPLOAD_BYTES, 'UPLOAD_TOO_LARGE', 'File exceeds 10 MiB.', 422)
        with path.open('rb') as stream:
            content = stream.read(MAX_UPLOAD_BYTES + 1)
        require(len(content) <= MAX_UPLOAD_BYTES, 'UPLOAD_TOO_LARGE', 'File exceeds 10 MiB.', 422)
        return content

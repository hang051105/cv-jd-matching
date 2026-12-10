from app.core.exceptions import require
from app.services.document_parser.limits import MAX_UPLOAD_BYTES


async def read_upload(upload):
    require(upload.size is None or upload.size <= MAX_UPLOAD_BYTES,
        'UPLOAD_TOO_LARGE', 'File exceeds 10 MiB.', 422)
    content = await upload.read(MAX_UPLOAD_BYTES + 1)
    require(len(content) <= MAX_UPLOAD_BYTES, 'UPLOAD_TOO_LARGE', 'File exceeds 10 MiB.', 422)
    return content

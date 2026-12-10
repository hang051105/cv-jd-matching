import pytest

from app.core.exceptions import WorkflowError
from app.services.workflow.storage import LocalDocumentStorage


def test_explicit_legacy_root_preserves_existing_document(tmp_path):
    document = tmp_path / 'cv.pdf'
    document.write_bytes(b'original bytes')
    storage = LocalDocumentStorage(tmp_path, legacy_root='E:/CV_JD_MATCHING/uploads')
    assert storage.read(r'E:\CV_JD_MATCHING\uploads\cv.pdf') == b'original bytes'
    assert storage.resolve(document) == document


@pytest.mark.parametrize('path', [
    r'E:\other\cv.pdf', r'F:\CV_JD_MATCHING\uploads\cv.pdf',
    r'E:\CV_JD_MATCHING\uploads\..\cv.pdf',
    r'E:\CV_JD_MATCHING\uploads\missing.pdf',
    r'E:\CV_JD_MATCHING\uploads\cv.pdf:stream',
])
def test_legacy_mapping_does_not_accept_unrelated_or_unsafe_paths(tmp_path, path):
    (tmp_path / 'cv.pdf').write_bytes(b'original')
    storage = LocalDocumentStorage(tmp_path, legacy_root='E:/CV_JD_MATCHING/uploads')
    with pytest.raises(WorkflowError, match='Document unavailable'):
        storage.resolve(path)


def test_legacy_mapping_requires_explicit_configuration(tmp_path):
    with pytest.raises(WorkflowError, match='Document unavailable'):
        LocalDocumentStorage(tmp_path).resolve(r'E:\CV_JD_MATCHING\uploads\cv.pdf')


def test_legacy_root_must_be_absolute(tmp_path):
    with pytest.raises(ValueError, match='absolute Windows'):
        LocalDocumentStorage(tmp_path, legacy_root='uploads')


import pytest

from app.domain.evidence import Evidence


@pytest.fixture
def evidence():
    return Evidence(document_id="doc-1", text="Python", start=0, end=6)

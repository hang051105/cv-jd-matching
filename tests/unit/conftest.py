import pytest


@pytest.fixture
def offline_documents(monkeypatch):
    """Bypass only Beanie's collection-initialization guard for model tests.

    Beanie 1.30 Document.__init__ calls get_motor_collection after Pydantic
    validation. No query/insert is mocked here. Validation and serialization
    still use real Beanie/Pydantic; database semantics require integration tests.
    """
    from beanie import Document

    monkeypatch.setattr(Document, "get_motor_collection", classmethod(lambda cls: None))

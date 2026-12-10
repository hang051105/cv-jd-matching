import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core import database
from app.models import DOCUMENT_MODELS


def test_settings_environment_and_masked_secret(monkeypatch):
    monkeypatch.setenv("MONGO_URI", "mongodb://user:secret@localhost:27017")
    monkeypatch.setenv("MONGO_DB_NAME", "phase2_unit")
    settings = Settings(_env_file=None)
    assert settings.mongo_db_name == "phase2_unit"
    assert "secret" not in repr(settings)
    assert "secret" not in settings.model_dump_json()


@pytest.mark.parametrize("name", ["", "has space", "bad/name", "bad.name", "bad\\name"])
def test_invalid_database_names(name):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mongo_uri="mongodb://localhost", mongo_db_name=name)


def test_init_registers_all_models_and_close_is_owned_by_caller(monkeypatch):
    client, db = Mock(), Mock()
    client.__getitem__ = Mock(return_value=db)
    db.command = AsyncMock()
    factory = Mock(return_value=client)
    initialize = AsyncMock()
    monkeypatch.setattr(database, "AsyncIOMotorClient", factory)
    monkeypatch.setattr(database, "init_beanie", initialize)
    settings = Settings(_env_file=None, mongo_uri="mongodb://localhost", mongo_db_name="unit")
    connection = asyncio.run(database.init_db(settings))
    initialize.assert_awaited_once_with(database=db, document_models=DOCUMENT_MODELS, allow_index_dropping=False)
    db.command.assert_awaited_once_with("ping")
    client.close.assert_not_called()
    connection.close()
    client.close.assert_called_once()


def test_init_failure_closes_client_and_propagates(monkeypatch):
    client, db = Mock(), Mock()
    client.__getitem__ = Mock(return_value=db)
    db.command = AsyncMock(side_effect=RuntimeError("connection failed"))
    initialize = AsyncMock()
    monkeypatch.setattr(database, "AsyncIOMotorClient", Mock(return_value=client))
    monkeypatch.setattr(database, "init_beanie", initialize)
    with pytest.raises(RuntimeError, match="connection failed"):
        asyncio.run(database.init_db(Settings(_env_file=None, mongo_uri="mongodb://localhost", mongo_db_name="unit")))
    client.close.assert_called_once()
    initialize.assert_not_awaited()

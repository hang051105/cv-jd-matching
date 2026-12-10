"""Importing this module does not create a client, open a socket, or seed data."""

from dataclasses import dataclass

from beanie import init_beanie
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from app.models import DOCUMENT_MODELS

from .config import Settings


@dataclass
class DatabaseConnection:
    client: AsyncIOMotorClient
    database: AsyncIOMotorDatabase

    def close(self) -> None:
        self.client.close()


async def init_db(settings: Settings | None = None) -> DatabaseConnection:
    """Explicitly connect and initialize declared indexes, never drop indexes.

    Beanie binds collection classes globally: one database per process/event loop.
    The caller owns shutdown and must call close(). No startup hook is installed.
    """
    settings = settings if settings is not None else Settings()
    client = AsyncIOMotorClient(
        settings.mongo_uri.get_secret_value(), tz_aware=True,
        serverSelectionTimeoutMS=5000,
    )
    try:
        database = client[settings.mongo_db_name]
        await database.command("ping")
        await init_beanie(database=database, document_models=DOCUMENT_MODELS, allow_index_dropping=False)
    except BaseException:
        client.close()
        raise
    return DatabaseConnection(client=client, database=database)

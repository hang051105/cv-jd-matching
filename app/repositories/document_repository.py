from app.models.document import StoredDocument

from .base import InsertRepository, object_id


class DocumentRepository(InsertRepository[StoredDocument]):
    def __init__(self):
        super().__init__(StoredDocument)

    async def get_by_id(self, document_id) -> StoredDocument | None:
        # Internal lookup: API must authorize via Job/Application first.
        return await self._get({"_id": object_id(document_id)})

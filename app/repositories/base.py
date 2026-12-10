from typing import Generic, TypeVar

from beanie import PydanticObjectId

from app.models.base import BaseDocument, utc_now


T = TypeVar("T", bound=BaseDocument)


def object_id(value: str | PydanticObjectId) -> PydanticObjectId:
    return PydanticObjectId(value)


def page_options(offset: int, limit: int) -> tuple[int, int]:
    if isinstance(offset, bool) or isinstance(limit, bool) or not isinstance(offset, int) or not isinstance(limit, int):
        raise ValueError("offset and limit must be integers")
    if offset < 0 or limit < 1:
        raise ValueError("offset must be >=0 and limit must be >=1")
    return offset, limit


class InsertRepository(Generic[T]):
    """No generic save/replace/delete: history collections are insert-only here."""

    def __init__(self, model: type[T]):
        self.model = model

    async def insert(self, document: T, *, session=None) -> T:
        if not isinstance(document, self.model):
            raise TypeError(f"Expected {self.model.__name__}")
        # Revalidation also catches invalid in-place mutations of nested models.
        validated = self.model.model_validate(document.model_dump(by_alias=True))
        return await validated.insert(session=session)

    async def _get(self, query: dict, *, session=None) -> T | None:
        return await self.model.find_one(query, session=session)

    async def _list(self, query: dict, *, offset=0, limit=50, session=None) -> list[T]:
        offset, limit = page_options(offset, limit)
        return await self.model.find(query, session=session).sort("_id").skip(offset).limit(limit).to_list()


async def mark_deleted(model, query: dict, *, deleted_by=None, session=None) -> bool:
    now = utc_now()
    updates = {"deleted_at": now, "updated_at": now}
    if deleted_by is not None:
        updates["deleted_by"] = object_id(deleted_by)
    result = await model.get_motor_collection().update_one(
        {**query, "deleted_at": None}, {"$set": updates}, session=session,
    )
    return result.modified_count == 1

from app.models.company import Company

from .base import InsertRepository, mark_deleted, object_id


class CompanyRepository(InsertRepository[Company]):
    def __init__(self):
        super().__init__(Company)

    async def get_by_id(self, company_id) -> Company | None:
        return await self._get({"_id": object_id(company_id), "deleted_at": None})

    async def list_companies(self, *, offset=0, limit=50) -> list[Company]:
        return await self._list({"deleted_at": None}, offset=offset, limit=limit)

    async def get_by_code(self, code: str) -> Company | None:
        return await self._get({'company_code': code, 'deleted_at': None,
            '$or': [{'registration_status': 'APPROVED'}, {'registration_status': {'$exists': False}}]})

    async def soft_delete(self, company_id) -> bool:
        return await mark_deleted(Company, {"_id": object_id(company_id)})

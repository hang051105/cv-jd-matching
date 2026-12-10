from app.models.user import User

from .base import InsertRepository, mark_deleted, object_id


class UserRepository(InsertRepository[User]):
    def __init__(self):
        super().__init__(User)

    async def get_by_email(self, email: str) -> User | None:
        # User email normalization is not defined by the frozen spec.
        return await self._get({"email": email, "deleted_at": None})

    async def get_by_id(self, user_id) -> User | None:
        return await self._get({"_id": object_id(user_id), "deleted_at": None})

    async def soft_delete(self, user_id) -> bool:
        return await mark_deleted(User, {"_id": object_id(user_id)})

    async def update_profile(self, user, values):
        from .workflow_repository import WorkflowRepository
        return await WorkflowRepository().transition(user,
            {'deleted_at': None, 'account_status': 'APPROVED', 'updated_at': user.updated_at,
             'password_hash': user.password_hash}, values)

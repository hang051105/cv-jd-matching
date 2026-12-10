from app.models.application import Application, ApplicationSubmission
from app.models.base import utc_now
from pymongo import ReturnDocument

from .base import InsertRepository, mark_deleted, object_id
from .job_repository import JobRepository


class ApplicationRepository(InsertRepository[Application]):
    def __init__(self):
        super().__init__(Application)

    async def get_application(self, job_id, candidate_id, company_id, *, include_deleted=False) -> Application | None:
        if await JobRepository().get_job_by_id(job_id, company_id) is None:
            return None
        query = {"job_id": object_id(job_id), "candidate_id": object_id(candidate_id)}
        if not include_deleted:
            query["deleted_at"] = None
        return await self._get(query)

    async def restore_for_reapply(self, job_id, candidate_id, company_id, *, session=None) -> Application | None:
        """Keep identity/current pointer; the later service adds a new submission."""
        if await JobRepository().get_job_by_id(job_id, company_id, session=session) is None:
            return None
        identity = {"job_id": object_id(job_id), "candidate_id": object_id(candidate_id)}
        row = await Application.get_motor_collection().find_one_and_update(
            {**identity, "deleted_at": {"$ne": None}},
            {"$set": {"deleted_at": None, "updated_at": utc_now()}},
            return_document=ReturnDocument.AFTER, session=session,
        )
        if row is not None:
            return Application.model_validate(row)
        return await self._get({**identity, "deleted_at": None}, session=session)

    async def get_by_id(self, application_id, company_id, *, session=None) -> Application | None:
        application = await self._get({"_id": object_id(application_id), "deleted_at": None}, session=session)
        if application is None or await JobRepository().get_job_by_id(application.job_id, company_id, session=session) is None:
            return None
        return application

    async def create_application(self, application: Application, *, session=None) -> Application:
        # Compound unique index resolves duplicate logical identity, including races.
        return await self.insert(application, session=session)

    async def get_current_submission(self, application_id, company_id) -> ApplicationSubmission | None:
        application = await self.get_by_id(application_id, company_id)
        if application is None or application.current_submission_id is None:
            return None
        return await ApplicationSubmission.find_one({"_id": application.current_submission_id, "application_id": application.id})

    async def compare_and_set_current_submission(self, application_id, company_id, expected_id, new_id, *, session=None) -> bool:
        """Data access CAS only; caller owns version allocation and the workflow."""
        application = await self.get_by_id(application_id, company_id, session=session)
        if application is None:
            return False
        submission = await ApplicationSubmission.find_one(
            {"_id": object_id(new_id), "application_id": application.id}, session=session,
        )
        if submission is None:
            raise ValueError("Submission does not belong to this application")
        result = await Application.get_motor_collection().update_one(
            {"_id": application.id, "deleted_at": None,
             "current_submission_id": object_id(expected_id) if expected_id is not None else None},
            {"$set": {"current_submission_id": submission.id, "updated_at": utc_now()}}, session=session,
        )
        return result.modified_count == 1

    async def soft_delete(self, application_id, company_id) -> bool:
        application = await self.get_by_id(application_id, company_id)
        if application is None:
            return False
        return await mark_deleted(Application, {"_id": application.id})


class SubmissionRepository(InsertRepository[ApplicationSubmission]):
    def __init__(self):
        super().__init__(ApplicationSubmission)

    async def get_submission(self, application_id, company_id, version_number: int) -> ApplicationSubmission | None:
        if await ApplicationRepository().get_by_id(application_id, company_id) is None:
            return None
        return await self._get({"application_id": object_id(application_id), "version_number": version_number})

    async def list_submissions(self, application_id, company_id, *, offset=0, limit=50) -> list[ApplicationSubmission]:
        if await ApplicationRepository().get_by_id(application_id, company_id) is None:
            return []
        return await self._list({"application_id": object_id(application_id)}, offset=offset, limit=limit)

    # No replacement of submitted_profile, version_number or source CV.

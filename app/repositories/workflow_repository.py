"""Additional Phase 11 data access. No extractor/matching/scoring code here."""
from pymongo.errors import DuplicateKeyError

from app.core.exceptions import WorkflowError, require
from app.models.base import utc_now
from app.models.job import Job, JobVersion
from app.models.application import Application, ApplicationSubmission
from app.models.document import StoredDocument
from app.models.scoring_config import ScoringConfig
from app.repositories.base import InsertRepository, object_id


class WorkflowRepository:
    async def processing_task_state(self, submission_id):
        row = await ApplicationSubmission.get_motor_collection().database.processing_tasks.find_one(
            {"_id": f"CV:{submission_id}"}, {"state": 1})
        return row.get("state") if row else None

    async def count(self, model, query):
        return await model.get_motor_collection().count_documents(query)

    async def company_statistics(self):
        from app.models.company import Company
        from app.models.user import User
        companies = await Company.get_motor_collection().find({'deleted_at': None},
            {'name': 1, 'company_code': 1, 'registration_status': 1}).sort('name', 1).to_list(length=None)
        jobs = await Job.get_motor_collection().aggregate([
            {'$match': {'deleted_at': None}},
            {'$group': {'_id': '$company_id', 'total': {'$sum': 1},
                'open': {'$sum': {'$cond': [{'$and': [{'$eq': ['$status', 'OPEN']},
                    {'$ne': [{'$ifNull': ['$active_version_id', None]}, None]}]}, 1, 0]}}}}
        ]).to_list(length=None)
        recruiters = await User.get_motor_collection().aggregate([
            {'$match': {'deleted_at': None, 'role': 'RECRUITER'}},
            {'$group': {'_id': '$company_id', 'total': {'$sum': 1},
                'pending': {'$sum': {'$cond': [{'$eq': ['$account_status', 'PENDING']}, 1, 0]}}}}
        ]).to_list(length=None)
        by_job, by_user = {r['_id']: r for r in jobs}, {r['_id']: r for r in recruiters}
        return [{'company_id': str(c['_id']), 'company_name': c['name'], 'company_code': c.get('company_code'), 'registration_status': c.get('registration_status', 'APPROVED'),
            'jobs': by_job.get(c['_id'], {}).get('total', 0), 'open_jobs': by_job.get(c['_id'], {}).get('open', 0),
            'recruiters': by_user.get(c['_id'], {}).get('total', 0),
            'pending_recruiters': by_user.get(c['_id'], {}).get('pending', 0)} for c in companies]

    async def publish(self, job, version):
        """Fail-closed standalone ordering, NOT a multi-document transaction.

        A failure between writes may make the public job unavailable. Published
        uniqueness prevents two live versions; no arbitrary 'latest' recovery.
        """
        published = await JobVersion.find({'job_id': job.id, 'status': 'PUBLISHED'}).limit(2).to_list()
        require(len(published) <= 1 and (published[0].id if published else None) == job.active_version_id,
            'PUBLICATION_STATE_INVALID', 'Published state requires explicit recovery.')
        if published:
            await self.transition(published[0], {'status': 'PUBLISHED'}, {'status': 'SUPERSEDED'})
        try:
            activated = await self.transition(version, {'status': 'CONFIRMED', 'deleted_at': None}, {'status': 'PUBLISHED'})
            await self.transition(job, {'active_version_id': job.active_version_id, 'updated_at': job.updated_at, 'deleted_at': None},
                {'active_version_id': activated.id, 'results_taxonomy_version': activated.taxonomy_version})
            return activated
        except Exception as exc:
            raise WorkflowError('PUBLICATION_INCOMPLETE', 'Publication interrupted; inspect exact version states before retrying.') from exc

    async def get(self, model, identifier):
        return await model.find_one({'_id': object_id(identifier)})

    async def insert(self, document):
        try:
            return await InsertRepository(type(document)).insert(document)
        except DuplicateKeyError as exc:
            raise WorkflowError('VERSION_CONFLICT', 'Concurrent identity/version update; reload before retrying.') from exc

    async def find(self, model, query, *, limit=100, offset=0):
        return await InsertRepository(model)._list(query, limit=limit, offset=offset)

    async def version(self, job_id, number):
        return await JobVersion.find_one({'job_id': object_id(job_id), 'version_number': number})

    async def next_version(self, model, owner_field, owner_id):
        latest = await model.find({owner_field: object_id(owner_id)}).sort('-version_number').limit(1).to_list()
        return latest[0].version_number + 1 if latest else 1  # unique index rejects races

    async def transition(self, document, expected, values):
        validated = type(document).model_validate(document.model_dump(by_alias=True) | values)
        data = validated.model_dump(by_alias=True)
        update = {key: data[key] for key in values}
        if hasattr(document, 'updated_at'):
            update['updated_at'] = utc_now()
        result = await type(document).get_motor_collection().update_one(
            {'_id': document.id, **expected}, {'$set': update})
        require(result.matched_count == 1, 'STATE_CONFLICT', 'Resource state changed; reload before retrying.')
        return await self.get(type(document), document.id)

    async def active_scoring(self, job_id):
        job = await self.get(Job, job_id)
        if job is not None and job.active_scoring_config_id is not None:
            selected = await self.get(ScoringConfig, job.active_scoring_config_id)
            require(selected is not None and selected.job_id == job.id,
                'SCORING_CONFIG_UNAVAILABLE', 'Selected scoring configuration is unavailable.')
            return selected
        rows = await ScoringConfig.find({'job_id': object_id(job_id), 'is_active': True}).limit(2).to_list()
        require(len(rows) == 1, 'SCORING_CONFIG_UNAVAILABLE', 'Exactly one active scoring configuration is required.')
        return rows[0]

    async def next_scoring_version(self, job_id):
        rows = await ScoringConfig.find({'job_id': object_id(job_id)}).sort('-version').limit(1).to_list()
        return rows[0].version + 1 if rows else 1

    async def current_submissions(self, job_id):
        apps = await Application.find({'job_id': object_id(job_id), 'deleted_at': None}).to_list()
        pairs = []
        for app in apps:
            if app.current_submission_id:
                submission = await self.get(ApplicationSubmission, app.current_submission_id)
                require(submission is not None and submission.application_id == app.id and submission.processing_status == 'PROCESSED',
                    'INVALID_CURRENT_SUBMISSION', 'Current submission must be a processed member of its application.')
                pairs.append((app, submission))
        return pairs

    async def save_parsed(self, document, fields):
        # Only fill a previously unparsed source; never silently replace canonical text.
        if document.canonical_text is not None:
            previous = document.model_dump()
            require(all(previous[key] == value for key, value in fields.items()),
                'DOCUMENT_VERSION_CONFLICT', 'Stored parsed document differs from parser output.')
            return document
        return await self.transition(document, {'canonical_text': None}, fields)

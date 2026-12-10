"""In-memory persistence adapter for workflow tests; no Motor or external services."""
from copy import deepcopy

from beanie import PydanticObjectId

from app.core.exceptions import require
from app.models.job import JobVersion
from app.models.application import Application, ApplicationSubmission
from app.models.scoring_config import ScoringConfig
from app.models.base import utc_now


class MemoryRepository:
    def __init__(self):
        self.rows, self.calls = {}, []

    async def insert(self, document):
        result = document.model_copy(deep=True)
        if result.id is None:
            result.id = PydanticObjectId()
        self.rows[type(result), str(result.id)] = result
        self.calls.append(('insert', type(result).__name__, str(result.id)))
        return result.model_copy(deep=True)

    async def get(self, model, identifier):
        row = self.rows.get((model, str(identifier)))
        return row.model_copy(deep=True) if row else None

    async def find(self, model, query, *, limit=100, offset=0):
        rows = [row.model_copy(deep=True) for (kind, _), row in self.rows.items()
            if kind is model and all(getattr(row, key) == value for key, value in query.items())]
        return sorted(rows, key=lambda r: str(r.id))[offset:offset + limit]

    async def next_version(self, model, owner_field, owner_id):
        rows = await self.find(model, {owner_field: owner_id})
        return max((r.version_number for r in rows), default=0) + 1

    async def transition(self, document, expected, values):
        current = await self.get(type(document), document.id)
        def matches(query):
            return all(any(matches(part) for part in value) if key == '$or' else
                (False if isinstance(value, dict) and value == {'$exists': False} else getattr(current, key) == value)
                for key, value in query.items())
        require(current is not None and matches(expected),
            'STATE_CONFLICT', 'Resource changed.')
        updated = type(document).model_validate(current.model_dump() | deepcopy(values))
        if hasattr(updated, 'updated_at'):
            updated.updated_at = utc_now()
        self.rows[type(document), str(document.id)] = updated
        self.calls.append(('transition', type(document).__name__, deepcopy(values)))
        return updated.model_copy(deep=True)

    async def version(self, job_id, number):
        rows = await self.find(JobVersion, {'job_id': job_id, 'version_number': number})
        return rows[0] if rows else None

    async def publish(self, job, version):
        if job.active_version_id:
            old = await self.get(JobVersion, job.active_version_id)
            await self.transition(old, {'status': 'PUBLISHED'}, {'status': 'SUPERSEDED'})
        activated = await self.transition(version, {'status': 'CONFIRMED'}, {'status': 'PUBLISHED'})
        await self.transition(job, {'active_version_id': job.active_version_id}, {'active_version_id': version.id})
        return activated

    async def save_parsed(self, document, fields):
        return await self.transition(document, {'canonical_text': None}, fields)

    async def active_scoring(self, job_id):
        from app.models.job import Job
        job = await self.get(Job, job_id)
        if job and job.active_scoring_config_id:
            selected = await self.get(ScoringConfig, job.active_scoring_config_id)
            require(selected is not None and selected.job_id == job.id, 'SCORING_CONFIG_UNAVAILABLE', 'Selected config missing.')
            return selected
        rows = await self.find(ScoringConfig, {'job_id': job_id, 'is_active': True})
        require(len(rows) == 1, 'SCORING_CONFIG_UNAVAILABLE', 'Exactly one config required.')
        return rows[0]

    async def next_scoring_version(self, job_id):
        rows = await self.find(ScoringConfig, {'job_id': job_id})
        return max((r.version for r in rows), default=0) + 1

    async def current_submissions(self, job_id):
        pairs = []
        for app in await self.find(Application, {'job_id': job_id, 'deleted_at': None}):
            if app.current_submission_id:
                sub = await self.get(ApplicationSubmission, app.current_submission_id)
                require(sub.processing_status == 'PROCESSED', 'INVALID_CURRENT_SUBMISSION', 'Current must be processed.')
                pairs.append((app, sub))
        return pairs

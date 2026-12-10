from hashlib import sha256
from uuid import uuid4

from app.core.exceptions import WorkflowError, require
from data_pipeline.errors import PipelineError
from .access import require_admin


class TaxonomyAdminService:
    def __init__(self, repository):
        self.repo = repository

    async def call(self, actor, action, *args, **kwargs):
        require_admin(actor)
        try:
            result = await getattr(self.repo, action)(*args, **kwargs)
        except PipelineError as exc:
            raise WorkflowError('INVALID_TAXONOMY', str(exc), 422) from exc
        if isinstance(result, dict):
            result.pop('_id', None)
            result.pop('operation_token', None)
        return result

    async def concept(self, actor, version, payload, concept_id=None):
        require_admin(actor)
        if concept_id is not None:
            require(payload.same_meaning, 'NEW_ID_REQUIRED',
                'Confirm unchanged meaning or create a new logical concept.', 422)
        row = payload.model_dump(exclude={'same_meaning', 'review_status'})
        row.update(concept_id=concept_id or 'taxonomy_' + sha256(uuid4().bytes).hexdigest(),
            review={'status': payload.review_status}, provenance={'reviewed_by': str(actor.id), 'source': 'admin_review'})
        return await self.call(actor, 'put_concept', version, row, create=concept_id is None,
            same_meaning=payload.same_meaning)

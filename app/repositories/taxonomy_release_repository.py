"""Administrative taxonomy writes. Never modifies a published version's concepts.

A per-version compare-and-set token excludes concurrent import/publish operations.
No multi-document transaction or replica set is required. A killed process leaves
its token in place: fail closed until an operator confirms the owner has stopped.
"""
from datetime import datetime, timezone
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from data_pipeline.errors import PipelineError
from data_pipeline.hashing import digest
from data_pipeline.taxonomy_release_validation import FIELDS, normalize_term, validate_artifact, validate_concepts, validate_transition


class TaxonomyReleaseRepository:
    def __init__(self, database):
        self.database = database
        self.versions = database['taxonomy_versions']
        self.concepts = database['taxonomy_concepts']

    async def ensure_indexes(self) -> None:
        await self.versions.create_index('version', unique=True, name='uq_taxonomy_version')
        await self.versions.create_index('status', name='ix_taxonomy_status')
        await self.versions.create_index('is_default', unique=True, partialFilterExpression={'is_default': True}, name='uq_taxonomy_default')
        await self.versions.create_index('draft_slot', unique=True, partialFilterExpression={'draft_slot': True}, name='uq_taxonomy_draft')
        await self.concepts.create_index([('taxonomy_version', 1), ('concept_id', 1)], unique=True, name='uq_taxonomy_concept')
        await self.concepts.create_index([('taxonomy_version', 1), ('entity_type', 1), ('normalized_canonical', 1)], unique=True, name='uq_taxonomy_canonical')
        await self.concepts.create_index('taxonomy_version', name='ix_taxonomy_version')
        await self.concepts.create_index('entity_type', name='ix_taxonomy_entity_type')

    async def get_version(self, version: str) -> dict | None:
        return await self.versions.find_one({'version': version})

    async def published_versions(self) -> list[dict]:
        return await self.versions.find({'status': 'PUBLISHED'}).to_list(length=None)

    async def default_version(self) -> str:
        rows = await self.versions.find({'is_default': True}).to_list(length=None)
        if len(rows) != 1 or rows[0]['status'] != 'PUBLISHED':
            raise PipelineError('Default runtime requires exactly one explicit PUBLISHED default')
        return rows[0]['version']

    async def read_concepts(self, version: str) -> list[dict]:
        return await self.concepts.find({'taxonomy_version': version}, {'_id': 0, **{k: 1 for k in FIELDS}}).to_list(length=None)

    async def verify(self, artifact: dict) -> list[dict]:
        rows = validate_concepts(await self.read_concepts(artifact['version']), stable_ids=True)
        if (len(rows) != artifact['concept_count'] or sum(len(c['aliases']) for c in rows) != artifact['alias_count']
                or digest(rows) != artifact['runtime_hash']):
            raise PipelineError('MongoDB count/alias/hash verification failed; publication blocked')
        return rows

    async def import_artifact(self, artifact: dict, *, publish: bool = False) -> dict:
        from .taxonomy_lifecycle_repository import taxonomy_guard
        async with taxonomy_guard(self.database):
            return await self._import_artifact(artifact, publish=publish)

    async def _import_artifact(self, artifact: dict, *, publish: bool = False) -> dict:
        rows = validate_artifact(artifact)
        await self.ensure_indexes()
        version = artifact['version']
        existing = await self.get_version(version)
        if existing is None and await self.published_versions():
            raise PipelineError('Clone a PUBLISHED base through taxonomy administration before creating another version')
        if existing is None or existing['status'] != 'PUBLISHED':
            drafts = await self.versions.find({'status': {'$in': ['DRAFT', 'VALIDATED']}}).to_list(length=None)
            if any(row['version'] != version for row in drafts):
                raise PipelineError('Another editable taxonomy snapshot already exists')
        now = datetime.now(timezone.utc)
        metadata = {k: artifact[k] for k in ('version', 'concept_count', 'alias_count', 'source_hash', 'runtime_hash')}
        metadata.update(status='DRAFT', fingerprint=artifact['runtime_hash'], source_artifact='taxonomy_draft.parquet',
                        created_at=now, validated_at=None, published_at=None, operation_token=None,
                        is_default=False, draft_slot=True)
        try:
            await self.versions.update_one({'version': version}, {'$setOnInsert': metadata}, upsert=True)
        except DuplicateKeyError:
            pass  # Another importer created the version; the token below arbitrates ownership.
        current = await self.get_version(version)
        if current.get('runtime_hash') != artifact['runtime_hash'] or current.get('source_hash') != artifact['source_hash']:
            raise PipelineError('Version already exists with different source/runtime hash; use a new version')
        if current['status'] == 'PUBLISHED':
            await self.verify(artifact)
            return {'status': 'PUBLISHED', 'no_op': True, 'mongo_import_count': 0,
                    'mongo_verified_count': len(rows), 'published_at': current['published_at']}
        if current['status'] not in ('DRAFT', 'VALIDATED'):
            raise PipelineError('Deprecated versions cannot be imported or republished')
        token = uuid4().hex
        claimed = await self.versions.find_one_and_update(
            {'version': version, 'status': {'$in': ['DRAFT', 'VALIDATED']}, 'operation_token': None,
             'runtime_hash': artifact['runtime_hash']}, {'$set': {'operation_token': token}}, return_document=ReturnDocument.AFTER)
        if claimed is None:
            raise PipelineError('Another taxonomy operation owns this version')
        guard = {'version': version, 'operation_token': token}
        try:
            if claimed['status'] == 'DRAFT':
                validate_transition('DRAFT', 'VALIDATED')
            await self.versions.update_one(guard, {'$set': {'status': 'VALIDATED', 'validated_at': now}})
            for row in rows:
                document = {**row, 'taxonomy_version': version, 'normalized_canonical': normalize_term(row['canonical']),
                            'normalized_aliases': [normalize_term(a) for a in row['aliases']],
                            'relations': row.get('relations', []), 'provenance': {'source_hash': artifact['source_hash']},
                            'review': {}, 'created_at': now}
                await self.concepts.replace_one({'taxonomy_version': version, 'concept_id': row['concept_id']}, document, upsert=True)
            # Do not silently remove unexpected existing data; verification fails closed.
            await self.verify(artifact)
            status = 'VALIDATED'
            published_at = None
            if publish:
                validate_transition(status, 'PUBLISHED')
                defaults = await self.versions.find({'is_default': True}).to_list(length=None)
                if len(defaults) > 1 or any(row['status'] != 'PUBLISHED' for row in defaults):
                    raise PipelineError('Invalid default state; publication blocked')
                for row in defaults:
                    await self.versions.update_one({'version': row['version'], 'is_default': True},
                        {'$set': {'is_default': False}})
                published_at = datetime.now(timezone.utc)
                result = await self.versions.update_one({**guard, 'status': 'VALIDATED'},
                    {'$set': {'status': 'PUBLISHED', 'published_at': published_at, 'draft_slot': False, 'is_default': True}})
                if result.modified_count != 1:
                    raise PipelineError('Publication compare-and-set failed')
                status = 'PUBLISHED'
            return {'status': status, 'no_op': False, 'mongo_import_count': len(rows),
                    'mongo_verified_count': len(rows), 'published_at': published_at}
        finally:
            await self.versions.update_one(guard, {'$set': {'operation_token': None}})

    async def deprecate(self, version: str) -> None:
        # Pinned historical snapshots must remain runtime-loadable.
        raise PipelineError('Published taxonomy is immutable; deprecation is disabled by snapshot lifecycle policy')

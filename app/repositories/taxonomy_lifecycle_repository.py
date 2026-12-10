"""Full snapshots with a global CAS writer guard; no transaction/replica set required.

An interrupted writer fails closed. Never expire another writer's token. Default
handoff clears the old pointer before installing the new one; there may briefly
be no default, but never two. Historical snapshot content is never changed.
"""
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.core.exceptions import require
from data_pipeline.hashing import digest
from data_pipeline.taxonomy_release_validation import FIELDS, normalize_term, validate_artifact, validate_concepts, validate_version
from .taxonomy_release_repository import TaxonomyReleaseRepository


@asynccontextmanager
async def taxonomy_guard(database):
    locks = database['taxonomy_lifecycle']
    try:
        await locks.update_one({'_id': 'writer'}, {'$setOnInsert': {'token': None}}, upsert=True)
    except DuplicateKeyError:
        pass
    token = uuid4().hex
    owned = await locks.find_one_and_update({'_id': 'writer', 'token': None},
        {'$set': {'token': token}}, return_document=ReturnDocument.AFTER)
    require(owned is not None, 'TAXONOMY_BUSY', 'Another taxonomy operation is in progress.')
    try:
        yield
    finally:
        await locks.update_one({'_id': 'writer', 'token': token}, {'$set': {'token': None}})


class TaxonomyLifecycleRepository(TaxonomyReleaseRepository):
    def __init__(self, database):
        super().__init__(database)
        self.database = database

    async def overview(self):
        rows = await self.versions.find({}).to_list(length=None)
        for row in rows:
            row.pop('_id', None)
            row.pop('operation_token', None)
        defaults = [r for r in rows if r.get('is_default')]
        drafts = [r for r in rows if r['status'] in ('DRAFT', 'VALIDATED')]
        require(len(defaults) <= 1 and all(r['status'] == 'PUBLISHED' for r in defaults),
            'TAXONOMY_DEFAULT_CORRUPT', 'Multiple or invalid default versions.')
        require(len(drafts) <= 1, 'TAXONOMY_DRAFT_CORRUPT', 'Multiple editable snapshots exist.')
        if drafts:
            draft = drafts[0]
            before = {r['concept_id']: r for r in await self.snapshot(draft['base_version'])} if draft.get('base_version') else {}
            after = {r['concept_id']: r for r in await self.snapshot(draft['version'])}
            compare_fields = ('canonical', 'entity_type', 'aliases', 'group', 'relations')
            changed = [identifier for identifier in before.keys() & after.keys()
                       if any(before[identifier].get(k) != after[identifier].get(k) for k in compare_fields)]
            draft['changes'] = {'added': len(after.keys() - before.keys()),
                'removed': len(before.keys() - after.keys()), 'modified': len(changed)}
            draft['change_count'] = sum(draft['changes'].values())
        return {'default': defaults[0] if defaults else None, 'draft': drafts[0] if drafts else None,
            'history': sorted([r for r in rows if r['status'] not in ('DRAFT', 'VALIDATED')], key=lambda r: r['version'])}

    async def snapshot(self, version):
        meta = await self.get_version(version)
        require(meta is not None and meta['status'] != 'DISCARDED', 'NOT_FOUND', 'Taxonomy not found.', 404)
        rows = await self.concepts.find({'taxonomy_version': version}).to_list(length=None)
        for row in rows:
            row.pop('_id', None)
        return sorted(rows, key=lambda r: (r['entity_type'], r['canonical'], r['concept_id']))

    async def draft(self, version):
        meta = await self.get_version(version)
        require(meta is not None and meta['status'] in ('DRAFT', 'VALIDATED'),
            'IMMUTABLE_TAXONOMY', 'Only an editable draft may be changed.')
        require(not meta.get('operation_token'), 'TAXONOMY_BUSY', 'Snapshot is being imported.')
        return meta

    async def clone(self, version, base_version, created_by, change_note):
        validate_version(version)
        async with taxonomy_guard(self.database):
            state = await self.overview()
            require(state['draft'] is None, 'DRAFT_ALREADY_EXISTS', 'Publish or discard the active draft first.')
            require(await self.get_version(version) is None, 'VERSION_EXISTS', 'Version is already reserved.')
            base = await self.get_version(base_version)
            require(base is not None and base['status'] == 'PUBLISHED', 'BASE_NOT_PUBLISHED', 'Choose a published base.')
            validate_version(base_version)
            require(tuple(map(int, version.split('.'))) > tuple(map(int, base_version.split('.'))),
                'INVALID_VERSION', 'New version must be greater than its base.', 422)
            await self.verify(base)
            rows = await self.snapshot(base_version)
            now = datetime.now(timezone.utc)
            # Reserve the slot before writing children. A failed clone remains
            # visibly incomplete and cannot validate/publish (clone_complete=False).
            meta = {'version': version, 'base_version': base_version, 'status': 'DRAFT',
                'is_default': False, 'draft_slot': True, 'created_by': created_by,
                'change_note': change_note, 'created_at': now, 'published_at': None,
                'source_artifact': 'admin_snapshot', 'source_hash': base['runtime_hash'],
                'operation_token': None, 'fingerprint': base['runtime_hash'],
                'runtime_hash': base['runtime_hash'], 'concept_count': len(rows),
                'alias_count': sum(len(r['aliases']) for r in rows), 'clone_complete': False}
            await self.versions.insert_one(meta)
            for row in rows:
                cloned = deepcopy(row)
                cloned.update(taxonomy_version=version, created_at=now)
                cloned['provenance'] = {**cloned.get('provenance', {}), 'base_taxonomy_version': base_version}
                await self.concepts.insert_one(cloned)
            await self.versions.update_one({'version': version, 'status': 'DRAFT'}, {'$set': {'clone_complete': True}})
            return await self.get_version(version)

    async def _dirty(self, version):
        await self.versions.update_one({'version': version}, {'$set': {'status': 'DRAFT',
            'validated_at': None, 'draft_slot': True, 'mutation_complete': False}})

    async def _complete(self, version):
        rows = await self.snapshot(version)
        await self.versions.update_one({'version': version}, {'$set': {'mutation_complete': True,
            'concept_count': len(rows), 'alias_count': sum(len(r['aliases']) for r in rows)}})

    async def put_concept(self, version, row, *, create=False, same_meaning=False):
        async with taxonomy_guard(self.database):
            meta = await self.draft(version)
            require(meta.get('clone_complete', True), 'INCOMPLETE_CLONE', 'Discard the incomplete clone.')
            key = {'taxonomy_version': version, 'concept_id': row['concept_id']}
            existing = await self.concepts.find_one(key)
            require((existing is None) == create, 'CONCEPT_STATE_CONFLICT', 'Concept already exists or is missing.')
            if create:
                # New meanings must not recycle an identity from ANY history.
                require(await self.concepts.find_one({'concept_id': row['concept_id']}) is None,
                    'CONCEPT_ID_REUSED', 'New concepts require a new logical ID.', 422)
            elif existing['entity_type'] != row['entity_type']:
                base_version = meta.get('base_version')
                require(base_version is not None and
                    tuple(map(int, version.split('.')))[:2] > tuple(map(int, base_version.split('.')))[:2],
                    'MINOR_VERSION_REQUIRED', 'Entity type correction requires MINOR or MAJOR version.', 422)
                require(same_meaning, 'NEW_ID_REQUIRED',
                    'Confirm unchanged meaning to retain this concept ID; otherwise create a new logical concept.', 422)
            candidate = {**(existing or {}), **row, **key,
                'normalized_canonical': normalize_term(row['canonical']),
                'normalized_aliases': [normalize_term(a) for a in row['aliases']]}
            for field in ('review', 'provenance'):
                candidate[field] = {**(existing or {}).get(field, {}), **row.get(field, {})}
            candidate.pop('_id', None)
            candidate.setdefault('created_at', datetime.now(timezone.utc))
            rows = await self.snapshot(version)
            proposed = [r for r in rows if r['concept_id'] != row['concept_id']] + [candidate]
            self.validate_rows(proposed, review_gate=False)
            await self._dirty(version)
            await self.concepts.replace_one(key, candidate, upsert=create)
            await self._complete(version)
            return candidate

    @staticmethod
    def validate_rows(rows, *, review_gate=True):
        if not rows and not review_gate:
            return []  # editable empty snapshot is allowed; publish still rejects it
        runtime = validate_concepts([{k: r[k] for k in FIELDS if k in r} for r in rows], stable_ids=True)
        from app.services.taxonomy_normalization import normalize_taxonomy_text
        owners = {}
        for row in rows:
            for term in [row['canonical'], *row['aliases']]:
                key = row['entity_type'], normalize_taxonomy_text(term)
                require(key not in owners or owners[key] == row['concept_id'], 'NORMALIZATION_COLLISION',
                        'Taxonomy terms collide after shared normalization.', 422)
                owners[key] = row['concept_id']
        ids = {r['concept_id'] for r in rows}
        for row in rows:
            for relation in row.get('relations', []):
                require(relation['target_concept_id'] in ids, 'INVALID_RELATION', 'Relation references a removed concept.', 422)
            if review_gate:
                require(row.get('review', {}).get('status', 'ACCEPT') in ('ACCEPT', 'MERGE'),
                    'REVIEW_INCOMPLETE', 'Resolve pending and needs-fix reviews before publishing.', 422)
        return runtime


    async def apply_reviewed_artifact(self, artifact):
        """Replace one editable cloned snapshot with a validated reviewed full artifact.

        This is intentionally separate from the legacy bootstrap importer. It never
        touches the published base version, never publishes automatically and never
        guesses cross-version semantic identity. The reviewed artifact's IDs are
        authoritative for the new snapshot; unchanged exact concepts naturally retain
        their deterministic IDs, while renamed/retyped concepts are treated as new
        identities unless they were explicitly edited through the admin lifecycle.
        """
        rows = validate_artifact(artifact)
        version = artifact['version']
        async with taxonomy_guard(self.database):
            meta = await self.draft(version)
            require(meta.get('clone_complete', True), 'INCOMPLETE_CLONE', 'Discard the incomplete clone.')
            base_version = meta.get('base_version')
            require(base_version, 'MISSING_BASE_VERSION', 'Reviewed snapshot sync requires a cloned draft.', 422)

            # A full reviewed snapshot can add/remove identities, so PATCH is not enough.
            base_rows = await self.read_concepts(base_version)
            before = {(r['concept_id'], r['entity_type']) for r in base_rows}
            after = {(r['concept_id'], r['entity_type']) for r in rows}
            base_numbers = tuple(map(int, base_version.split('.')))
            numbers = tuple(map(int, version.split('.')))
            require(before == after or numbers[:2] > base_numbers[:2], 'MINOR_VERSION_REQUIRED',
                'Reviewed snapshot identity changes require MINOR or MAJOR increment.', 422)

            now = datetime.now(timezone.utc)
            await self._dirty(version)
            # Draft-only replacement. A failure leaves mutation_complete=False and cannot publish.
            await self.concepts.delete_many({'taxonomy_version': version})
            documents = []
            for row in rows:
                documents.append({**row, 'taxonomy_version': version,
                    'normalized_canonical': normalize_term(row['canonical']),
                    'normalized_aliases': [normalize_term(a) for a in row['aliases']],
                    'relations': row.get('relations', []),
                    'provenance': {'source': 'reviewed_offline_artifact',
                                   'source_hash': artifact['source_hash'],
                                   'base_taxonomy_version': base_version},
                    'review': {'status': 'ACCEPT'}, 'created_at': now})
            if documents:
                await self.concepts.insert_many(documents)

            await self.versions.update_one({'version': version}, {'$set': {
                'status': 'DRAFT', 'source_artifact': f'taxonomy_v{version}.json',
                'source_hash': artifact['source_hash'], 'runtime_hash': artifact['runtime_hash'],
                'fingerprint': artifact['runtime_hash'], 'concept_count': len(rows),
                'alias_count': sum(len(r['aliases']) for r in rows),
                'mutation_complete': True, 'validated_at': None}})

            # Verify exact count/alias/hash before making the draft VALIDATED.
            await self.verify(artifact)
            await self.versions.update_one({'version': version, 'status': 'DRAFT'}, {'$set': {
                'status': 'VALIDATED', 'validated_at': now, 'mutation_complete': True}})
            return await self.get_version(version)

    async def remove(self, version, concept_id):
        async with taxonomy_guard(self.database):
            await self.draft(version)
            rows = await self.snapshot(version)
            require(any(r['concept_id'] == concept_id for r in rows), 'NOT_FOUND', 'Concept not found.', 404)
            remaining = [r for r in rows if r['concept_id'] != concept_id]
            self.validate_rows(remaining, review_gate=False)
            await self._dirty(version)
            await self.concepts.delete_one({'taxonomy_version': version, 'concept_id': concept_id})
            await self._complete(version)

    async def merge(self, version, survivor_id, removed_id):
        async with taxonomy_guard(self.database):
            await self.draft(version)
            rows = await self.snapshot(version)
            by_id = {r['concept_id']: r for r in rows}
            require(survivor_id != removed_id and survivor_id in by_id and removed_id in by_id,
                'INVALID_MERGE', 'Choose two distinct existing concepts.', 422)
            survivor, removed = by_id[survivor_id], by_id[removed_id]
            require(survivor['entity_type'] == removed['entity_type'], 'INVALID_MERGE', 'Entity types must agree.', 422)
            aliases = {normalize_term(a): a for a in survivor['aliases']}
            for alias in [removed['canonical'], *removed['aliases']]:
                if normalize_term(alias) != normalize_term(survivor['canonical']):
                    aliases.setdefault(normalize_term(alias), alias)
            survivor['aliases'] = [aliases[k] for k in sorted(aliases)]
            survivor['normalized_aliases'] = [normalize_term(a) for a in survivor['aliases']]
            survivor['review'] = {'status': 'ACCEPT', 'merged_concept_ids': [
                *survivor.get('review', {}).get('merged_concept_ids', []), removed_id]}
            remaining = [r for r in rows if r['concept_id'] != removed_id]
            # Redirect explicit relations within the new snapshot only.
            survivor['relations'] = survivor.get('relations', []) + removed.get('relations', [])
            for row in remaining:
                relations = {(rel['type'], survivor_id if rel['target_concept_id'] == removed_id else rel['target_concept_id'])
                    for rel in row.get('relations', [])}
                row['relations'] = [{'type': kind, 'target_concept_id': target} for kind, target in sorted(relations)
                    if target != row['concept_id']]
            self.validate_rows(remaining, review_gate=False)
            await self._dirty(version)
            # A failed write is intentionally not publishable: removed row
            # still owns its aliases until all replacements have succeeded.
            for row in remaining:
                await self.concepts.replace_one({'taxonomy_version': version, 'concept_id': row['concept_id']}, row)
            await self.concepts.delete_one({'taxonomy_version': version, 'concept_id': removed_id})
            await self._complete(version)

    async def _validate(self, version):
        meta = await self.draft(version)
        require(meta.get('clone_complete', True), 'INCOMPLETE_CLONE', 'Discard the incomplete clone.')
        require(meta.get('mutation_complete', True), 'INCOMPLETE_MUTATION', 'Repair or discard the incomplete draft before publication.')
        rows = self.validate_rows(await self.snapshot(version))
        if meta.get('base_version'):
            base_rows = await self.read_concepts(meta['base_version'])
            before = {(r['concept_id'], r['entity_type']) for r in base_rows}
            after = {(r['concept_id'], r['entity_type']) for r in rows}
            base_numbers = tuple(map(int, meta['base_version'].split('.')))
            numbers = tuple(map(int, version.split('.')))
            require(before == after or numbers[:2] > base_numbers[:2], 'MINOR_VERSION_REQUIRED',
                'Concept additions/removals/merges/type changes require MINOR or MAJOR increment.', 422)
        updates = {'status': 'VALIDATED', 'validated_at': datetime.now(timezone.utc),
            'concept_count': len(rows), 'alias_count': sum(len(r['aliases']) for r in rows),
            'runtime_hash': digest(rows), 'fingerprint': digest(rows)}
        await self.versions.update_one({'version': version}, {'$set': updates})
        return await self.get_version(version)

    async def validate(self, version):
        async with taxonomy_guard(self.database):
            return await self._validate(version)

    async def publish(self, version):
        async with taxonomy_guard(self.database):
            await self.overview()  # fail on corrupt defaults/draft slots
            existing = await self.get_version(version)
            if existing and existing['status'] == 'PUBLISHED':
                await self.verify(existing)
                return existing  # exact version retry, never republish or change default
            meta = await self._validate(version)
            await self.verify(meta)
            old = await self.versions.find({'is_default': True}).to_list(length=None)
            for row in old:
                await self.versions.update_one({'version': row['version'], 'is_default': True}, {'$set': {'is_default': False}})
            result = await self.versions.update_one({'version': version, 'status': 'VALIDATED'}, {'$set': {
                'status': 'PUBLISHED', 'is_default': True, 'draft_slot': False, 'published_at': datetime.now(timezone.utc)}})
            require(result.modified_count == 1, 'PUBLICATION_INCOMPLETE', 'Publication failed; no default is inferred.')
            return await self.get_version(version)

    async def set_default(self, version):
        """Explicit admin bootstrap/selection; never infer from latest or count."""
        async with taxonomy_guard(self.database):
            await self.overview()
            meta = await self.get_version(version)
            require(meta is not None and meta['status'] == 'PUBLISHED', 'NOT_PUBLISHED', 'Only published snapshots may be default.')
            await self.verify(meta)
            for row in await self.versions.find({'is_default': True}).to_list(length=None):
                await self.versions.update_one({'version': row['version']}, {'$set': {'is_default': False}})
            await self.versions.update_one({'version': version, 'status': 'PUBLISHED'}, {'$set': {'is_default': True}})

    async def discard(self, version):
        async with taxonomy_guard(self.database):
            meta = await self.get_version(version)
            if meta is None:
                return  # Retrying an already completed deletion is harmless.
            require(meta['status'] in ('DRAFT', 'VALIDATED', 'DISCARDED')
                and not meta.get('published_at') and not meta.get('is_default'),
                'IMMUTABLE_TAXONOMY', 'Only an editable draft may be deleted.')
            require(not meta.get('operation_token'), 'TAXONOMY_BUSY', 'Snapshot is being imported.')
            # Block publication before deleting children. If interrupted, discard
            # can resume without exposing a partial draft as a publishable version.
            await self.versions.update_one({'version': version}, {'$set': {'status': 'DISCARDED',
                'is_default': False, 'draft_slot': False}})
            await self.concepts.delete_many({'taxonomy_version': version})
            await self.versions.delete_one({'version': version, 'status': 'DISCARDED'})

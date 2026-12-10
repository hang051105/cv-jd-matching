import asyncio
from copy import deepcopy

import pytest

from app.core.exceptions import WorkflowError
from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository, taxonomy_guard
from app.services.taxonomy_service import TaxonomyService
from data_pipeline.errors import PipelineError
from data_pipeline.taxonomy_release_validation import concept_id
from tests.unit.repositories.test_taxonomy_release_repository import repository, artifact


def test_batch_publish_exact_retry_and_change_summary():
    async def run():
        repo = await setup()
        original = deepcopy(await repo.snapshot('1.0.0'))
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Batch')
        for name in ['Event Streaming', 'Automation']:
            await repo.put_concept('1.1.0', dict(concept_id='new_' + name.replace(' ', '_'), entity_type='TECHNICAL_SKILL',
                canonical=name, aliases=[], group=None), create=True)
        state = await repo.overview()
        assert state['default']['version'] == '1.0.0'
        assert state['draft']['change_count'] == 2 and state['draft']['changes']['added'] == 2
        first = await repo.publish('1.1.0')
        assert await repo.publish('1.1.0') == first
        assert await repo.snapshot('1.0.0') == original
        assert (await repo.overview())['draft'] is None
    asyncio.run(run())


async def setup():
    legacy = repository()
    await legacy.import_artifact(artifact(), publish=True)
    repo = TaxonomyLifecycleRepository(legacy.database)
    await repo.set_default('1.0.0')
    return repo


def test_clone_edit_publish_full_snapshot_stable_id_and_old_runtime():
    async def run():
        repo = await setup()
        old = deepcopy(await repo.snapshot('1.0.0'))
        await repo.clone('1.0.1', '1.0.0', 'admin', 'Spelling correction')
        row = (await repo.snapshot('1.0.1'))[0]
        row['canonical'] = 'Python language'
        await repo.put_concept('1.0.1', row)
        await repo.publish('1.0.1')
        assert await repo.snapshot('1.0.0') == old
        assert (await repo.snapshot('1.0.1'))[0]['concept_id'] == old[0]['concept_id']
        assert (await repo.get_version('1.0.0'))['status'] == 'PUBLISHED'
        assert not (await repo.get_version('1.0.0'))['is_default']
        runtime = TaxonomyService(repo)
        await runtime.refresh()
        assert runtime.version == '1.0.1'
        await runtime.refresh('1.0.0')
        assert runtime.lookup('Python', 'TECHNICAL_SKILL')['canonical'] == 'Python'
        for operation in [repo.put_concept('1.0.0', row), repo.remove('1.0.0', row['concept_id']), repo.discard('1.0.0')]:
            with pytest.raises(WorkflowError, match='editable draft'):
                await operation
    asyncio.run(run())


def test_single_draft_discard_and_guard_ownership():
    async def run():
        repo = await setup()
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Add skills')
        with pytest.raises(WorkflowError, match='active draft'):
            await repo.clone('1.2.0', '1.0.0', 'admin', 'Another')
        async with taxonomy_guard(repo.database):
            token = repo.database['taxonomy_lifecycle'].rows[0]['token']
            with pytest.raises(WorkflowError, match='in progress'):
                await repo.discard('1.1.0')
            assert repo.database['taxonomy_lifecycle'].rows[0]['token'] == token
        assert repo.database['taxonomy_lifecycle'].rows[0]['token'] is None
        await repo.discard('1.1.0')
        assert await repo.get_version('1.1.0') is None
        assert await repo.read_concepts('1.1.0') == []
        assert [v['version'] for v in (await repo.overview())['history']] == ['1.0.0']
        with pytest.raises(WorkflowError, match='not found'):
            await repo.snapshot('1.1.0')
        await repo.discard('1.1.0')
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Reuse canceled version')
    asyncio.run(run())


def test_interrupted_discard_is_not_readable_or_publishable_and_can_retry():
    async def run():
        repo = await setup()
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Draft')
        await repo.validate('1.1.0')
        original = repo.concepts.delete_many
        async def fail(query):
            raise RuntimeError('delete interrupted')
        repo.concepts.delete_many = fail
        with pytest.raises(RuntimeError):
            await repo.discard('1.1.0')
        with pytest.raises(WorkflowError):
            await repo.publish('1.1.0')
        with pytest.raises(WorkflowError):
            await repo.snapshot('1.1.0')
        repo.concepts.delete_many = original
        await repo.discard('1.1.0')
        assert await repo.get_version('1.1.0') is None
        assert await repo.read_concepts('1.1.0') == []
        assert (await repo.get_version('1.0.0'))['is_default']
        assert len(await repo.snapshot('1.0.0')) == 1
    asyncio.run(run())


def test_pending_collision_minor_increment_and_merge_gate():
    async def run():
        repo = await setup()
        await repo.clone('1.0.1', '1.0.0', 'admin', 'New concept')
        row = dict(concept_id=concept_id('TECHNICAL_SKILL', 'CPython'), entity_type='TECHNICAL_SKILL',
            canonical='CPython', aliases=[], group='Programming', review={'status': 'PENDING'})
        await repo.put_concept('1.0.1', row, create=True)
        with pytest.raises(WorkflowError, match='pending'):
            await repo.publish('1.0.1')
        row['review']['status'] = 'ACCEPT'
        await repo.put_concept('1.0.1', row)
        with pytest.raises(WorkflowError, match='MINOR'):
            await repo.validate('1.0.1')
        await repo.discard('1.0.1')
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Merge aliases')
        row['concept_id'] = concept_id('TECHNICAL_SKILL', 'CPython new meaning identity')
        await repo.put_concept('1.1.0', row, create=True)
        survivor = concept_id('TECHNICAL_SKILL', 'Python')
        await repo.merge('1.1.0', survivor, row['concept_id'])
        await repo.publish('1.1.0')
        rows = await repo.snapshot('1.1.0')
        assert len(rows) == 1 and rows[0]['concept_id'] == survivor
        assert 'CPython' in rows[0]['aliases']
        assert (await repo.snapshot('1.0.0'))[0]['aliases'] == ['Py']
    asyncio.run(run())


def test_collision_and_historical_identity_reuse_rejected():
    async def run():
        repo = await setup()
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Review')
        row = dict(concept_id=concept_id('TECHNICAL_SKILL', 'Other'), entity_type='TECHNICAL_SKILL',
            canonical='Other', aliases=['Py'], group=None, review={'status': 'ACCEPT'})
        with pytest.raises(PipelineError, match='collision'):
            await repo.put_concept('1.1.0', row, create=True)
        row['concept_id'] = concept_id('TECHNICAL_SKILL', 'Python')
        with pytest.raises(WorkflowError):
            await repo.put_concept('1.1.0', row, create=True)
    asyncio.run(run())


def test_publish_failure_never_installs_two_defaults_and_clears_owned_lock():
    async def run():
        repo = await setup()
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Publish')
        original = repo.versions.update_one
        async def fail(query, update, **kwargs):
            if update.get('$set', {}).get('status') == 'PUBLISHED':
                raise RuntimeError('write failure')
            return await original(query, update, **kwargs)
        repo.versions.update_one = fail
        with pytest.raises(RuntimeError):
            await repo.publish('1.1.0')
        assert len([r for r in repo.versions.rows if r.get('is_default')]) == 0
        assert repo.database['taxonomy_lifecycle'].rows[0]['token'] is None
        with pytest.raises(PipelineError, match='explicit'):
            await TaxonomyService(repo).refresh()
    asyncio.run(run())


def test_missing_or_corrupt_default_never_selects_latest():
    async def run():
        repo = await setup()
        await repo.versions.update_one({'version': '1.0.0'}, {'$set': {'is_default': False}})
        with pytest.raises(PipelineError, match='explicit'):
            await repo.default_version()
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Draft')
        await repo.versions.update_one({'version': '1.1.0'}, {'$set': {'is_default': True}})
        with pytest.raises(PipelineError, match='explicit'):
            await repo.default_version()
        with pytest.raises(WorkflowError, match='invalid default'):
            await repo.publish('1.1.0')
    asyncio.run(run())


def test_partial_clone_cannot_publish_and_can_be_discarded():
    async def run():
        repo = await setup()
        original = repo.concepts.insert_one
        async def fail(row):
            raise RuntimeError('clone interrupted')
        repo.concepts.insert_one = fail
        with pytest.raises(RuntimeError):
            await repo.clone('1.1.0', '1.0.0', 'admin', 'Clone')
        repo.concepts.insert_one = original
        with pytest.raises(WorkflowError, match='incomplete clone'):
            await repo.publish('1.1.0')
        assert (await repo.get_version('1.0.0'))['is_default']
        await repo.discard('1.1.0')
    asyncio.run(run())


def test_taxonomy_indexes_guard_single_default_and_single_editable_slot():
    from app.models.taxonomy import TaxonomyVersion
    indexes = {i.document['name']: i.document for i in TaxonomyVersion.Settings.indexes}
    for name, field in [('uq_taxonomy_default', 'is_default'), ('uq_taxonomy_draft', 'draft_slot')]:
        assert indexes[name]['unique'] is True
        assert indexes[name]['partialFilterExpression'] == {field: True}


@pytest.mark.parametrize('version', ['1.1.0', '2.0.0'])
def test_type_correction_preserves_logical_id_and_published_history(version):
    async def run():
        repo = await setup()
        old = deepcopy(await repo.snapshot('1.0.0'))
        await repo.clone(version, '1.0.0', 'admin', 'Correct classification, unchanged meaning')
        row = (await repo.snapshot(version))[0]
        cid = row['concept_id']
        row.update(entity_type='ROLE', group='BACKEND')
        await repo.put_concept(version, row, same_meaning=True)
        await repo.publish(version)
        corrected = (await repo.snapshot(version))[0]
        assert corrected['concept_id'] == cid
        assert corrected['entity_type'] == 'ROLE'
        assert await repo.snapshot('1.0.0') == old
    asyncio.run(run())


def test_type_correction_requires_explicit_same_meaning_confirmation():
    async def run():
        repo = await setup()
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Correction')
        before = deepcopy(await repo.snapshot('1.1.0'))
        row = deepcopy(before[0])
        row.update(entity_type='ROLE', group='BACKEND')
        with pytest.raises(WorkflowError, match='Confirm unchanged meaning') as error:
            await repo.put_concept('1.1.0', row, same_meaning=False)
        assert error.value.code == 'NEW_ID_REQUIRED'
        assert await repo.snapshot('1.1.0') == before
    asyncio.run(run())


def test_patch_type_correction_rejected_at_save_and_validate():
    async def run():
        repo = await setup()
        await repo.clone('1.0.1', '1.0.0', 'admin', 'Patch')
        before = deepcopy(await repo.snapshot('1.0.1'))
        row = deepcopy(before[0])
        row.update(entity_type='ROLE', group='BACKEND')
        with pytest.raises(WorkflowError) as error:
            await repo.put_concept('1.0.1', row, same_meaning=True)
        assert error.value.code == 'MINOR_VERSION_REQUIRED'
        assert await repo.snapshot('1.0.1') == before
        # Simulate an out-of-band invalid draft; publication must still refuse it.
        await repo.concepts.replace_one({'taxonomy_version': '1.0.1', 'concept_id': row['concept_id']}, row)
        for action in (repo.validate, repo.publish):
            with pytest.raises(WorkflowError) as error:
                await action('1.0.1')
            assert error.value.code == 'MINOR_VERSION_REQUIRED'
        assert (await repo.get_version('1.0.0'))['is_default']
    asyncio.run(run())

def test_apply_reviewed_artifact_replaces_only_draft_and_leaves_published_base_immutable():
    async def run():
        repo = await setup()
        old = deepcopy(await repo.snapshot('1.0.0'))
        await repo.clone('1.1.0', '1.0.0', 'admin', 'Reviewed full snapshot')

        async def delete_many(query):
            repo.concepts.rows = [r for r in repo.concepts.rows if not repo.concepts.matches(r, query)]

        async def insert_many(rows):
            repo.concepts.rows.extend(deepcopy(rows))

        repo.concepts.delete_many = delete_many
        repo.concepts.insert_many = insert_many

        rows = [
            dict(concept_id=concept_id('TECHNICAL_SKILL', 'Python'), entity_type='TECHNICAL_SKILL',
                 canonical='Python', aliases=['Py'], group='Programming'),
            dict(concept_id=concept_id('TECHNICAL_SKILL', 'Docker'), entity_type='TECHNICAL_SKILL',
                 canonical='Docker', aliases=[], group='DevOps'),
        ]
        from data_pipeline.hashing import digest
        from data_pipeline.taxonomy_release_validation import validate_concepts
        rows = validate_concepts(rows)
        reviewed = dict(version='1.1.0', status='VALIDATED', concepts=rows, concept_count=2,
                        alias_count=1, source_hash='b' * 64, runtime_hash=digest(rows))
        result = await repo.apply_reviewed_artifact(reviewed)
        assert result['status'] == 'VALIDATED'
        assert result['concept_count'] == 2
        assert await repo.snapshot('1.0.0') == old
        current = await repo.snapshot('1.1.0')
        assert {r['canonical'] for r in current} == {'Python', 'Docker'}
        assert result['runtime_hash'] == reviewed['runtime_hash']
    asyncio.run(run())


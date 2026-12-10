"""In-memory storage double exercises the repository's publication failure gates."""
import asyncio
import copy
from types import SimpleNamespace

import pytest

from app.repositories.taxonomy_release_repository import TaxonomyReleaseRepository
from app.services.taxonomy_service import TaxonomyService
from data_pipeline.errors import PipelineError
from data_pipeline.hashing import digest
from data_pipeline.taxonomy_release_validation import concept_id


def artifact(version='1.0.0'):
    rows = [dict(concept_id=concept_id('TECHNICAL_SKILL', 'Python'), entity_type='TECHNICAL_SKILL',
                 canonical='Python', aliases=['Py'], group='Programming')]
    return dict(version=version, status='VALIDATED', concepts=rows, concept_count=1,
                alias_count=1, source_hash='a' * 64, runtime_hash=digest(rows))


class Collection:
    def __init__(self):
        self.rows = []

    @staticmethod
    def matches(row, query):
        return all(row.get(k) in v['$in'] if isinstance(v, dict) else row.get(k) == v for k, v in query.items())

    async def create_index(self, *args, **kwargs):
        pass

    async def find_one(self, query):
        return copy.deepcopy(next((r for r in self.rows if self.matches(r, query)), None))

    async def update_one(self, query, update, upsert=False):
        row = next((r for r in self.rows if self.matches(r, query)), None)
        if row is None and upsert:
            row = copy.deepcopy(query)
            row.update(copy.deepcopy(update.get('$setOnInsert', {})))
            self.rows.append(row)
        if row is None:
            return SimpleNamespace(modified_count=0)
        row.update(copy.deepcopy(update.get('$set', {})))
        return SimpleNamespace(modified_count=1)

    async def find_one_and_update(self, query, update, **kwargs):
        row = await self.find_one(query)
        if row is None:
            return None
        await self.update_one(query, update)
        return await self.find_one({'version': row['version']} if 'version' in row else {'_id': row['_id']})

    async def insert_one(self, row):
        self.rows.append(copy.deepcopy(row))

    async def delete_one(self, query):
        self.rows = [r for r in self.rows if not self.matches(r, query)]

    async def delete_many(self, query):
        self.rows = [r for r in self.rows if not self.matches(r, query)]

    async def insert_many(self, rows):
        self.rows.extend(copy.deepcopy(list(rows)))

    async def replace_one(self, query, document, upsert=False):
        self.rows = [r for r in self.rows if not self.matches(r, query)]
        self.rows.append(copy.deepcopy(document))

    def find(self, query, projection=None):
        rows = copy.deepcopy([r for r in self.rows if self.matches(r, query)])
        if projection:
            rows = [{k: v for k, v in r.items() if projection.get(k)} for r in rows]
        async def to_list(length=None):
            return rows
        return SimpleNamespace(to_list=to_list)


def repository():
    return TaxonomyReleaseRepository({'taxonomy_versions': Collection(), 'taxonomy_concepts': Collection(), 'taxonomy_lifecycle': Collection()})


def test_import_publish_idempotent_immutable_and_runtime():
    async def run():
        repo, item = repository(), artifact()
        await repo.import_artifact(item)
        await repo.import_artifact(item)
        assert len(repo.concepts.rows) == 1
        runtime = TaxonomyService(repo)
        with pytest.raises(PipelineError, match='PUBLISHED'):
            await runtime.refresh('1.0.0')
        result = await repo.import_artifact(item, publish=True)
        assert result['status'] == 'PUBLISHED'
        before = copy.deepcopy(repo.concepts.rows)
        assert (await repo.import_artifact(item, publish=True))['no_op']
        assert repo.concepts.rows == before
        changed = copy.deepcopy(item)
        changed['concepts'][0]['group'] = 'Different'
        changed['runtime_hash'] = digest(changed['concepts'])
        with pytest.raises(PipelineError, match='different'):
            await repo.import_artifact(changed, publish=True)
        await runtime.refresh()
        assert runtime.lookup('ＰＹ', 'TECHNICAL_SKILL')['canonical'] == 'Python'
        assert runtime.lookup('py', 'ROLE') is None
        assert len(runtime.scan_text('Using Py.')) == 1
        returned = runtime.lookup('Py', 'TECHNICAL_SKILL')
        returned['canonical'] = 'mutated'
        assert runtime.lookup('Py', 'TECHNICAL_SKILL')['canonical'] == 'Python'
        with pytest.raises(PipelineError, match='Clone'):
            await repo.import_artifact(artifact('2.0.0'), publish=True)
        from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository
        admin = TaxonomyLifecycleRepository(repo.database)
        await admin.clone('2.0.0', '1.0.0', 'admin', 'Reviewed full snapshot')
        await admin.publish('2.0.0')
        await runtime.refresh()
        assert runtime.version == '2.0.0'
        await admin.set_default('1.0.0')
        await runtime.refresh()
        assert runtime.version == '1.0.0'  # newest published is not implicitly default
        await runtime.refresh('2.0.0')
        with pytest.raises(PipelineError, match='immutable'):
            await repo.deprecate('2.0.0')
        await runtime.refresh('2.0.0')
    asyncio.run(run())


@pytest.mark.parametrize('failure', [RuntimeError('write failed'), KeyboardInterrupt()])
def test_import_failure_never_publishes_releases_token(failure):
    async def run():
        repo = repository()
        async def fail(*args, **kwargs):
            raise failure
        repo.concepts.replace_one = fail
        with pytest.raises(type(failure)):
            await repo.import_artifact(artifact(), publish=True)
        version = await repo.get_version('1.0.0')
        assert version['status'] == 'VALIDATED'
        assert version['operation_token'] is None
    asyncio.run(run())


def test_corruption_blocks_publish_and_concurrent_owner_is_not_removed():
    async def run():
        repo, item = repository(), artifact()
        await repo.import_artifact(item)
        repo.concepts.rows.append(copy.deepcopy(repo.concepts.rows[0]))
        async def no_write(*args, **kwargs):
            pass
        repo.concepts.replace_one = no_write
        with pytest.raises(PipelineError):
            await repo.import_artifact(item, publish=True)
        assert (await repo.get_version('1.0.0'))['status'] == 'VALIDATED'
        repo.versions.rows[0]['operation_token'] = 'other-owner'
        with pytest.raises(PipelineError, match='owns'):
            await repo.import_artifact(item, publish=True)
        assert repo.versions.rows[0]['operation_token'] == 'other-owner'
    asyncio.run(run())


@pytest.mark.parametrize('change', ['group', 'alias', 'count'])
def test_post_import_content_verification_blocks_publication(change):
    async def run():
        repo, item = repository(), artifact()
        original = repo.concepts.replace_one
        async def corrupt(*args, **kwargs):
            await original(*args, **kwargs)
            if change == 'group':
                repo.concepts.rows[0]['group'] = 'Corrupt'
            elif change == 'alias':
                repo.concepts.rows[0]['aliases'] = ['Changed']
            else:
                repo.concepts.rows.clear()
        repo.concepts.replace_one = corrupt
        with pytest.raises(PipelineError):
            await repo.import_artifact(item, publish=True)
        assert (await repo.get_version('1.0.0'))['status'] == 'VALIDATED'
        assert (await repo.get_version('1.0.0'))['operation_token'] is None
    asyncio.run(run())

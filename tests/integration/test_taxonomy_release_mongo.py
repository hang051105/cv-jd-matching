"""Opt-in real MongoDB tests, always using an isolated disposable database."""
import asyncio
from uuid import uuid4
from pathlib import Path
import json
import os
from datetime import date

import pytest
from motor.motor_asyncio import AsyncIOMotorClient

from app.repositories.taxonomy_release_repository import TaxonomyReleaseRepository
from app.services.taxonomy_service import TaxonomyService
from data_pipeline.hashing import digest
from data_pipeline.taxonomy_release_validation import concept_id

pytestmark = pytest.mark.integration


def test_taxonomy_release_real_mongo(mongo_uri):
    async def run():
        name = 'cvjd_phase4f_test_' + uuid4().hex
        client = AsyncIOMotorClient(mongo_uri, tz_aware=True, serverSelectionTimeoutMS=5000)
        try:
            db = client[name]
            # Existing Phase 2 nonunique index must coexist with the new unique index.
            await db.taxonomy_concepts.create_index([('taxonomy_version', 1), ('entity_type', 1), ('normalized_canonical', 1)], name='ix_taxonomy_canonical')
            repo = TaxonomyReleaseRepository(db)
            rows = [dict(concept_id=concept_id('TECHNICAL_SKILL', 'C++'), entity_type='TECHNICAL_SKILL',
                         canonical='C++', aliases=['cpp'], group=None)]
            item = dict(version='1.0.0', status='VALIDATED', concept_count=1, alias_count=1,
                        source_hash='a' * 64, runtime_hash=digest(rows), concepts=rows)
            await repo.import_artifact(item)
            await repo.import_artifact(item, publish=True)
            assert (await repo.import_artifact(item))['no_op']
            assert await db.taxonomy_concepts.count_documents({}) == 1
            runtime = TaxonomyService(repo)
            await runtime.refresh('1.0.0')
            assert runtime.lookup('CPP', 'TECHNICAL_SKILL')['canonical'] == 'C++'
        finally:
            try:
                if name.startswith('cvjd_phase4f_test_') and db.name == name:
                    await client.drop_database(name)
            finally:
                client.close()
    asyncio.run(run())


@pytest.mark.parametrize('base_version,new_version', [('3.1.0','3.2.0'), ('3.2.0','3.3.0'), ('3.3.0','3.4.0'), ('3.3.0','3.9.0'), ('4.2.10','4.2.11')])
def test_reviewed_snapshot_publish_pin_and_rollback(mongo_uri, base_version, new_version, tmp_path):
    """Real Mongo lifecycle, using only this test's isolated disposable database."""
    from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.domain.scoring import ScoringConfig
    from tests.unit.matching.conftest import mention, cv_of, jd_of
    from data_pipeline.errors import PipelineError
    root = Path(__file__).resolve().parents[2]
    base = json.loads((root / f'data/taxonomy_runtime/taxonomy_v{base_version}.json').read_text(encoding='utf-8'))
    candidate_dir = root / 'data'
    if new_version in ('3.4.0', '3.9.0'):
        configured = os.getenv('TEST_TAXONOMY_CANDIDATE_DATA_DIR')
        if configured:
            candidate_dir = Path(configured).resolve()
            if not candidate_dir.is_relative_to((root / 'data').resolve()):
                raise ValueError('Candidate staging directory must be inside workspace data')
        elif not (candidate_dir / f'taxonomy_runtime/taxonomy_v{new_version}.json').exists():
            pytest.skip('In-progress candidate requires an explicit staging directory')
    artifact = json.loads((candidate_dir / f'taxonomy_runtime/taxonomy_v{new_version}.json').read_text(encoding='utf-8'))
    async def run():
        name = 'cvjd_release_audit_' + uuid4().hex
        client = AsyncIOMotorClient(mongo_uri, tz_aware=True, serverSelectionTimeoutMS=5000)
        db = client[name]
        try:
            repo = TaxonomyLifecycleRepository(db)
            await repo.import_artifact(base, publish=True)
            base_rows = await repo.verify(base)
            runtime = TaxonomyService(repo)
            await runtime.refresh(base_version)
            python = runtime.lookup('Python', 'TECHNICAL_SKILL')['concept_id']
            jd, cv = jd_of(mention('Python', concept=python)), cv_of(mention('Python', assertion='USED', concept=python))
            jd.taxonomy_version = cv.taxonomy_version = base_version
            matcher, config = MatchingEngine(runtime), ScoringConfig()
            before = matcher.match(jd, cv, reference_date=date(2026, 10, 8))
            score_before = ScoringEngine().score(before, config, config_version='fixed-job-config', jd_metadata=jd)
            await repo.clone(new_version, base_version, 'release-audit', 'Reviewed corrections')
            validated = await repo.apply_reviewed_artifact(artifact)
            assert validated['status'] == 'VALIDATED'
            assert await repo.default_version() == base_version
            with pytest.raises(PipelineError, match='PUBLISHED'):
                await TaxonomyService(repo).refresh(new_version)
            published = await repo.publish(new_version)
            assert published['status'] == 'PUBLISHED' and await repo.default_version() == new_version
            actual = await repo.verify(artifact)
            new_runtime = TaxonomyService(repo)
            await new_runtime.refresh()
            assert new_runtime.version == new_version
            assert new_runtime.lookup('CI', 'TECHNICAL_SKILL')['canonical'] == 'Continuous Integration'
            after = matcher.match(jd, cv, reference_date=date(2026, 10, 8))
            score_after = ScoringEngine().score(after, config, config_version='fixed-job-config', jd_metadata=jd)
            assert before == after and score_before == score_after
            assert await repo.verify(base) == base_rows
            # Old batches retain their pinned version; mixing snapshots fails closed.
            with pytest.raises(ValueError, match='versions must agree'):
                MatchingEngine(new_runtime).match(jd, cv, reference_date=date(2026, 10, 8))
            await repo.set_default(base_version)
            assert await repo.default_version() == base_version
            rollback_runtime = TaxonomyService(repo)
            await rollback_runtime.refresh()
            assert rollback_runtime.version == base_version
            assert (await repo.get_version(new_version))['status'] == 'PUBLISHED'
            # A corrupt published snapshot is rejected, then restored inside this test DB only.
            first = actual[0]
            await db.taxonomy_concepts.update_one({'taxonomy_version': new_version, 'concept_id': first['concept_id']},
                                                   {'$set': {'canonical': first['canonical'] + ' tampered'}})
            with pytest.raises(PipelineError, match='verification failed'):
                await repo.verify(artifact)
            await db.taxonomy_concepts.update_one({'taxonomy_version': new_version, 'concept_id': first['concept_id']},
                                                   {'$set': {'canonical': first['canonical']}})
            assert len(await repo.verify(artifact)) == artifact['concept_count']
            report = dict(status='PASSED', environment='Isolated disposable MongoDB test database',
                base_version=base_version, version=new_version, runtime_hash=artifact['runtime_hash'],
                verified_count=len(actual), draft_not_runtime_loadable=True, clone_sync_validate_publish=True,
                rollback_default=True, old_pinned_matching_and_scoring_unchanged=True,
                version_mixing_rejected=True, tampered_hash_rejected=True, historical_snapshot_unchanged=True,
                production_database_modified=False)
            # Test diagnostics belong to the disposable test directory, never
            # to the reviewed source snapshot (which may be mounted read-only).
            report_dir = tmp_path / f'taxonomy_nguyen_v{new_version}'
            report_dir.mkdir(parents=True, exist_ok=True)
            (report_dir / 'staging_validation.json').write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        finally:
            try:
                if name.startswith('cvjd_release_audit_') and db.name == name:
                    await client.drop_database(name)
            finally:
                client.close()
    asyncio.run(run())

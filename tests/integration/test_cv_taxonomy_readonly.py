"""Opt-in, read-only smoke against the existing published taxonomy."""
import asyncio
import os

import pytest
from motor.motor_asyncio import AsyncIOMotorClient

from app.domain.document import ParsedDocument
from app.repositories.taxonomy_release_repository import TaxonomyReleaseRepository
from app.services.taxonomy_service import TaxonomyService
from app.services.cv_extractor import CVExtractor

pytestmark = pytest.mark.integration


@pytest.mark.skipif(os.environ.get('RUN_CV_TAXONOMY_SMOKE') != '1', reason='Requires explicit read-only smoke opt-in')
def test_cv_real_published_taxonomy_readonly():
    async def run():
        uri, database = os.environ.get('SMOKE_MONGO_URI'), os.environ.get('SMOKE_MONGO_DB')
        if not uri or not database:
            pytest.fail('Explicit SMOKE_MONGO_URI and SMOKE_MONGO_DB are required; no development DB fallback')
        client = AsyncIOMotorClient(uri, tz_aware=True, serverSelectionTimeoutMS=5000)
        try:
            repository = TaxonomyReleaseRepository(client[database])
            # The database's published default unless a version is chosen explicitly.
            version = os.environ.get('SMOKE_TAXONOMY_VERSION') or await repository.default_version()
            assert version, 'The smoke database has no default taxonomy version'
            before = await repository.get_version(version)
            assert before is not None and before['status'] == 'PUBLISHED'
            taxonomy = TaxonomyService(repository)
            await taxonomy.refresh(version)
            assert len(taxonomy.by_id) == before['concept_count']
            assert sum(len(c['aliases']) for c in taxonomy.by_id.values()) == before['alias_count']
            doc = ParsedDocument(canonical_text='Experience\nBackend Developer — Java Solutions\n2022–Present\nUsed Python and Postgres\nLearning React\nSkills\nUnlistedPhaseSixToken', parsing_method='TEXT')
            result = CVExtractor(taxonomy).extract(doc, document_id='readonly-cv-smoke')
            assert result.taxonomy_version == version
            assert any(m.surface == 'Python' and m.normalization_method == 'EXACT' and m.assertion == 'USED' for m in result.mentions)
            assert any(m.surface == 'Postgres' and m.normalization_method == 'ALIAS' for m in result.mentions)
            assert any(m.surface == 'React' and m.assertion == 'LEARNING' for m in result.mentions)
            assert any(m.surface == 'UnlistedPhaseSixToken' and m.normalization_method == 'UNRESOLVED' for m in result.mentions)
            assert not any(m.surface == 'Java' for m in result.mentions)
            assert await repository.get_version(version) == before
        finally:
            client.close()
    asyncio.run(run())

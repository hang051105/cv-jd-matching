"""Explicit opt-in smoke test against the user's published taxonomy: reads ONLY."""
import asyncio
import os

import pytest
from motor.motor_asyncio import AsyncIOMotorClient

from app.domain.document import ParsedDocument
from app.repositories.taxonomy_release_repository import TaxonomyReleaseRepository
from app.services.taxonomy_service import TaxonomyService
from app.services.jd_extractor import JDExtractor

pytestmark = pytest.mark.integration


@pytest.mark.skipif(os.environ.get('RUN_JD_TAXONOMY_SMOKE') != '1', reason='Read-only published-taxonomy smoke requires explicit opt-in')
def test_jd_real_published_taxonomy_readonly():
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
            service = TaxonomyService(repository)
            await service.refresh(version)
            assert len(service.by_id) == before['concept_count']
            assert sum(len(c['aliases']) for c in service.by_id.values()) == before['alias_count']
            extractor = JDExtractor(service)
            document = ParsedDocument(canonical_text='Requirements\nPython và Postgres\nNode.js / NestJS / hoặc công nghệ tương đương\nCó ít nhất 3 năm kinh nghiệm BA trong B2B SaaS\nSQL, R hoặc Python\nSQL và R hoặc Python', parsing_method='TEXT')
            result = extractor.extract(document, document_id='readonly-smoke')
            assert result.taxonomy_version == version
            assert any(m.surface == 'Postgres' and m.normalization_method == 'ALIAS' for m in result.mentions)
            assert any(m.surface == 'Python' and m.normalization_method == 'EXACT' for m in result.mentions)
            assert result.requirement_clauses[1].expression.type == 'OPEN_ANY_OF'
            experience = next(a.experience_constraint for a in result.requirement_atoms if a.experience_constraint)
            by_id = {m.id: m for m in result.mentions}
            # Bound to the SaaS industry whether or not this release defines it.
            assert 'SaaS' in by_id[experience.industry_mention_id].surface
            assert by_id[experience.industry_mention_id].entity_type == 'INDUSTRY'
            # Current approved list grammar: comma + final OR scopes alternatives.
            assert result.requirement_clauses[-2].expression.type == 'ANY_OF'
            assert result.requirement_clauses[-1].expression.type == 'AMBIGUOUS'
            assert any(m.surface == 'R' for m in result.mentions)
            assert await repository.get_version(version) == before
        finally:
            client.close()
    asyncio.run(run())

"""NORM-01/02/03: synthetic semantic decisions, no inference or application DB."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.domain.entity import EntityMention, CandidateMention, SemanticSuggestion
from app.domain.evidence import Evidence
from app.services.processing.normalization import normalize_mentions, NormalizationSnapshots
from app.services.taxonomy_normalization import NORMALIZATION_VERSION
from tests.unit.workflow.test_normalization_snapshots import StoredCollection
from tests.unit.test_taxonomy_normalization import load, concept


def mention(cls):
    surface = 'trao doi ro rang'
    return cls(id='m', entity_type='SOFT_SKILL', surface=surface,
        concept_id='communication', canonical_name='Communication',
        normalization_method='SEMANTIC', normalization_score=.94,
        evidence=Evidence(document_id='source', text=surface, start=0, end=len(surface)),
        semantic_suggestions=[SemanticSuggestion(concept_id='communication', canonical='Communication',
            entity_type='SOFT_SKILL', similarity=.94, model='synthetic-test', model_revision='fixed',
            taxonomy_version='test-published')],
        **({'assertion': 'STATED'} if cls is CandidateMention else {}))


@pytest.mark.parametrize('cls', [EntityMention, CandidateMention])
def test_norm01_semantic_mapping_preserves_provenance_without_lexical_alias(cls):
    taxonomy = load([concept('Communication', identifier='communication')])
    raw = mention(cls)
    before = raw.model_dump()
    result = normalize_mentions([raw], taxonomy, source_taxonomy_version=taxonomy.version)[0]
    assert result.model_dump() == before
    assert raw.model_dump() == before and result is not raw


@pytest.mark.parametrize('change', ['removed', 'type', 'release'])
def test_norm02_invalid_or_different_release_mapping_needs_revalidation(change):
    rows = [] if change == 'removed' else [concept('Communication', identifier='communication',
        kind='TECHNICAL_SKILL' if change == 'type' else 'SOFT_SKILL')]
    taxonomy = load(rows)
    raw = mention(CandidateMention)
    result = normalize_mentions([raw], taxonomy,
        source_taxonomy_version='older' if change == 'release' else taxonomy.version)[0]
    assert result.concept_id is None and result.normalization_method == 'UNRESOLVED'
    assert 'SEMANTIC_MAPPING_REVALIDATION_REQUIRED' in result.detection_reasons
    assert raw.concept_id == 'communication'


def test_norm03_old_cache_retained_new_policy_builds_fresh_snapshot_then_warm_read():
    taxonomy = load([concept('Communication', identifier='communication')])
    async def run():
        class Source(SimpleNamespace):
            def model_copy(self, update):
                return Source(**(vars(self) | update))
        source = Source(id='raw', taxonomy_version=taxonomy.version,
            extractor_version='synthetic-v1', mentions=[mention(CandidateMention)])
        old = dict(kind='CV', source_id='raw', taxonomy_version=taxonomy.version,
            normalizer_version='1.2.11', mentions=[], _id='historical')
        collection = StoredCollection()
        await collection.insert_one(deepcopy(old))
        original_old = deepcopy(collection.rows[0])
        async def pinned(version):
            assert version == taxonomy.version
            return taxonomy
        snapshots = NormalizationSnapshots({'normalization_snapshots': collection}, SimpleNamespace(taxonomy=pinned))
        cold, first = await snapshots.get('CV', source, taxonomy.version)
        warm, second = await snapshots.get('CV', source, taxonomy.version)
        assert first == second and len(collection.rows) == 2
        assert cold.mentions == warm.mentions == source.mentions
        assert collection.rows[0] == original_old
        assert collection.rows[1]['normalizer_version'] == NORMALIZATION_VERSION
    asyncio.run(run())

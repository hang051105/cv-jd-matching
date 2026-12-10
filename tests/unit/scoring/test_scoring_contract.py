import ast
from decimal import Decimal, localcontext
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.scoring import ScoringConfig
from app.services.scoring import ScoringEngine, ScoringDraft
from .conftest import atomic, bundle, temporal


def test_determinism_immutability_confidence_and_serialization():
    draft, jd = bundle(atomic(category='certification', assertion='PREPARING', status='PARTIAL'))
    config = ScoringConfig()
    before = (draft.model_dump(), jd.model_dump(), config.model_dump())
    engine = ScoringEngine()
    first = engine.score(draft, config, config_version='v1', jd_metadata=jd)
    assert first == engine.score(draft, config, config_version='v1', jd_metadata=jd)
    assert before == (draft.model_dump(), jd.model_dump(), config.model_dump())
    draft.requirement_matches[0].confidence = .001
    assert first == engine.score(draft, config, config_version='v1', jd_metadata=jd)
    assert ScoringDraft.model_validate_json(first.model_dump_json()) == first
    first.scoring_config.certification_weights.exact_preparing = .1
    assert config.certification_weights.exact_preparing == .6


def test_decimal_context_does_not_change_scoring():
    draft, jd = bundle(atomic(category='experience', temporal=temporal(24)))
    with localcontext() as context:
        context.prec = 5
        low = ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    with localcontext() as context:
        context.prec = 50
        high = ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    assert low == high
    assert low.requirement_scores[0].score != Decimal('.66667')


def test_weight_rescore_preserves_matching_and_changes_effective_weights():
    draft, jd = bundle(atomic('cert', category='certification', assertion='PREPARING', status='PARTIAL'),
        atomic('experience', category='experience', temporal=temporal(54)))
    before = draft.model_dump()
    engine = ScoringEngine()
    first = engine.score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    custom = ScoringConfig(category_weights={'technical': 0, 'experience': .5, 'education': 0,
        'soft_skill': 0, 'language': 0, 'certification': .5})
    second = engine.score(draft, custom, config_version='config-2', jd_metadata=jd)
    assert first.requirement_scores == second.requirement_scores
    assert first.category_scores != second.category_scores
    assert before == draft.model_dump()


@pytest.mark.parametrize('group,field,value', [
    ('category_weights', 'technical', -.1), ('importance_weights', 'low', -1),
    ('evidence_weights', 'used', 1.1), ('concept_weights', 'exact', float('nan')),
    ('education_weights', 'degree', .9), ('certification_weights', 'exact_obtained', -.1),
    ('special_rules', 'strict_gt_boundary_score', 2), ('role_weights', 'related', float('inf')),
])
def test_mutated_invalid_config_revalidated(group, field, value):
    config = ScoringConfig()
    setattr(getattr(config, group), field, value)
    draft, jd = bundle(atomic())
    with pytest.raises(ValidationError):
        ScoringEngine().score(draft, config, config_version='v1', jd_metadata=jd)


def test_parent_and_child_cannot_both_be_scoring_units():
    draft, jd = bundle(atomic('a'), atomic('b'), expression='ANY_OF')
    draft.requirement_matches.append(draft.requirement_matches[0].children[0].model_copy(deep=True))
    with pytest.raises(ValueError, match='one top-level'):
        ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)


def test_corrupt_primary_metadata_rejected():
    draft, jd = bundle(atomic())
    draft.audit['clause:c-a'].primary_candidate_mention_id = 'absent'
    with pytest.raises(ValueError, match='Primary'):
        ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)


def test_version_and_jd_metadata_mismatch_rejected():
    draft, jd = bundle(atomic())
    jd.taxonomy_version = 'wrong'
    with pytest.raises(ValueError, match='version'):
        ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    with pytest.raises(ValueError, match='version'):
        ScoringEngine().score(draft, ScoringConfig(), config_version='')


def test_no_rematch_reextract_conversion_database_clock_or_ranking():
    root = Path(__file__).resolve().parents[3] / 'app/services/scoring'
    forbidden = {'beanie', 'motor', 'pymongo', 'fastapi', 'sentence_transformers', 'jd_extractor',
        'cv_extractor', 'document_parser', 'taxonomy_service', 'concepts', 'language', 'temporal_engine', 'ranking'}
    for path in root.glob('*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(set(alias.name.split('.')) & forbidden for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert not (set((node.module or '').split('.')) & forbidden)
                assert not any(alias.name in ('MatchingEngine', 'TemporalEngine', 'LanguageTable') for alias in node.names)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in ('match', 'calculate', 'convert', 'extract', 'today', 'now', 'utcnow')

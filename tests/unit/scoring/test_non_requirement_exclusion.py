from app.domain.scoring import ScoringConfig
from app.services.scoring import ScoringEngine
from app.services.processing.engine_pipeline import resolve_runtime_scores, scoring_diagnostics
from .conftest import atomic, bundle


def test_non_requirement_with_unknown_score_never_blocks_known_requirement():
    draft, jd = bundle(atomic('known'), atomic('info', assertion='UNKNOWN', status='UNKNOWN'))
    jd.requirement_clauses[1].requiredness = 'INFORMATIONAL'
    jd.requirement_clauses[1].importance = None
    draft.requirement_clauses = jd.requirement_clauses
    raw = ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    assert raw.final_score == 100
    info = next(u for u in raw.requirement_scores if u.requirement_id == 'info')
    assert info.score is None
    assert info.inputs['excluded_from_total'] == 'NON_REQUIREMENT'
    resolved = resolve_runtime_scores(raw)
    assert resolved.final_score == 100
    assert 'SKILL_EVIDENCE_UNRESOLVED' not in scoring_diagnostics(resolved)


def test_only_non_requirements_produce_no_score_not_perfect_score():
    draft, jd = bundle(atomic(), requiredness='RESPONSIBILITY')
    raw = ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    assert raw.final_score is None
    assert not any(c.active for c in raw.category_scores)

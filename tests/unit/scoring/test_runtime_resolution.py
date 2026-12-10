from decimal import Decimal, localcontext
from app.services.processing.engine_pipeline import resolve_runtime_scores, legacy_scores
from .conftest import atomic, score, temporal


def test_unavailable_known_duration_blocks_scoring_without_exclusion():
    raw = score(atomic(category='experience', temporal=temporal(None)))
    resolved = resolve_runtime_scores(raw)
    assert resolved.requirement_scores[0].score is None
    assert 'excluded_from_total' not in resolved.requirement_scores[0].inputs
    assert resolved.final_score is None
    assert legacy_scores(resolved).final_score is None
    assert 'SCORING_INCOMPLETE' in resolved.diagnostics
    assert resolve_runtime_scores(resolved) == resolved


def test_unassigned_category_blocks_total_and_preserves_criteria():
    raw = score(atomic())
    valid = raw.requirement_scores[0]
    unknown = valid.model_copy(deep=True,update={'requirement_id':'unknown','score':None,'diagnostics':['SKILL_EVIDENCE_UNRESOLVED']})
    mixed = valid.model_copy(deep=True,update={'requirement_id':'mixed','category':None,'diagnostics':['MIXED_OR_UNKNOWN_EXPRESSION_CATEGORY']})
    reference = valid.model_copy(deep=True,update={'requirement_id':'reference','score':Decimal(0),'requiredness':'INFORMATIONAL'})
    raw.requirement_scores.extend([unknown,mixed,reference])
    resolved = resolve_runtime_scores(raw)
    assert resolved.final_score is None
    assert resolved.requirement_scores[1].score == 0
    with localcontext() as context:
        context.prec = 34
        assert resolved.required_score == valid.score * 200 / 3
    assert len(resolved.requirement_scores) == 4
    assert resolved.requirement_scores[-1].inputs['excluded_from_total'] == 'NON_REQUIREMENT'
    assert resolve_runtime_scores(resolved) == resolved
def test_unknown_and_child_does_not_discard_known_siblings():
    raw = score(atomic('known'), atomic('unknown',status='UNKNOWN',assertion='UNKNOWN'), expression='ALL_OF')
    resolved = resolve_runtime_scores(raw)
    root = resolved.requirement_scores[0]
    assert root.score == Decimal('.5') and resolved.final_score == 50
    assert 'partial_scoring' not in root.inputs
    assert root.children[1].score == 0
    assert 'excluded_from_total' not in root.children[1].inputs
    assert 'SCORING_INCOMPLETE' not in resolved.diagnostics
    assert resolve_runtime_scores(resolved) == resolved


def test_cross_category_and_scores_each_child_in_its_category():
    raw = score(
        atomic('tech'),
        atomic('soft', category='soft_skill', status='UNKNOWN', assertion='UNKNOWN'),
        expression='ALL_OF',
    )
    resolved = resolve_runtime_scores(raw)
    root = resolved.requirement_scores[0]
    assert root.inputs['score_by_child_category']
    assert {c.category: c.score for c in resolved.category_scores if c.active} == {
        'technical': 1, 'soft_skill': 0,
    }
    assert resolved.required_score == 50
    assert resolved.final_score.quantize(Decimal('.01')) == Decimal('77.78')
    assert resolve_runtime_scores(resolved) == resolved

def test_unknown_or_child_contributes_zero_and_preserves_known_maximum():
    raw = score(atomic('known'), atomic('unknown',status='UNKNOWN',assertion='UNKNOWN'), expression='ANY_OF')
    resolved = resolve_runtime_scores(raw)
    assert resolved.final_score == 100
    assert resolved.requirement_scores[0].children[1].score == 0
    assert resolved.requirement_scores[0].inputs['winning_child'] == 'known'
    assert 'UNRESOLVED_EXPRESSION_CHILD_SCORE' not in resolved.requirement_scores[0].diagnostics


def test_unresolved_nested_logic_preserves_independent_siblings():
    from app.domain.requirement import RequirementExpression
    from app.domain.matching import RequirementMatch
    from app.domain.scoring import ScoringConfig
    from app.services.matching.models import MatchAudit
    from app.services.scoring import ScoringEngine
    from .conftest import bundle
    draft, jd = bundle(atomic('known'), atomic('unknown'), expression='ALL_OF')
    root = jd.requirement_clauses[0].expression
    root.children[1] = RequirementExpression(type='AMBIGUOUS', children=[root.children[1]])
    draft.requirement_clauses = jd.requirement_clauses
    draft.requirement_matches[0].children[1] = RequirementMatch(requirement_id='c/1',status='UNKNOWN')
    draft.audit['clause:c/1'] = MatchAudit(expression_type='AMBIGUOUS')
    raw = ScoringEngine().score(draft,ScoringConfig(),config_version='v1',jd_metadata=jd)
    resolved = resolve_runtime_scores(raw)
    assert resolved.requirement_scores[0].children[1].score is None
    assert resolved.requirement_scores[0].children[1].category == 'technical'
    assert 'excluded_from_total' not in resolved.requirement_scores[0].children[1].inputs
    assert resolved.final_score is None
    assert 'SCORING_INCOMPLETE' in resolved.diagnostics

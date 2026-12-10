"""R03/SCORE-01/JD-D08: unsupported quantity survives draft and never earns credit."""
import pytest
from app.core.exceptions import WorkflowError
from app.domain.requirement import NumericConstraint, JDExtractionResult
from app.domain.scoring import ScoringConfig
from app.services.jobs.review_validation import validate_positive_scoring_scope
from app.services.processing.engine_pipeline import resolve_runtime_scores
from app.services.scoring import ScoringEngine
from tests.unit.scoring.conftest import atomic, bundle


@pytest.mark.parametrize('field', ['numeric_constraint', 'skill_duration'])
@pytest.mark.parametrize('resolved', [False, True])
def test_unsupported_constraint_roundtrip_publish_and_defensive_score(field, resolved):
    item = atomic()
    setattr(item[1].atom, field, NumericConstraint(comparator='GTE', value=3, unit='years'))
    if resolved:
        item[1].atom.resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    matching, jd = bundle(item)
    restored = JDExtractionResult.model_validate_json(jd.model_dump_json())
    assert getattr(restored.requirement_atoms[0], field).value == 3
    if field == 'numeric_constraint':
        with pytest.raises(WorkflowError) as error:
            validate_positive_scoring_scope(restored, ScoringConfig())
        assert error.value.code == 'UNSUPPORTED_SCORING_CONSTRAINT'
    else:
        validate_positive_scoring_scope(restored, ScoringConfig())
    scores = ScoringEngine().score(matching, ScoringConfig(), config_version='v1', jd_metadata=restored)
    assert scores.final_score is None
    assert scores.requirement_scores[0].score is None
    assert ('UNSUPPORTED_SCORING_CONSTRAINT' if field == 'numeric_constraint' else 'DURATION_NOT_VERIFIED') in scores.requirement_scores[0].diagnostics
    assert resolve_runtime_scores(scores).final_score is None
    # Explicit non-scoring retains the quantity but is allowed as draft content.
    restored.requirement_clauses[0].requiredness = 'INFORMATIONAL'
    from app.services.jobs.review_validation import validate_scoring_requirements
    assert validate_scoring_requirements(restored) == {}
    assert getattr(restored.requirement_atoms[0], field).value == 3


def test_simple_supported_skill_still_scores():
    matching, jd = bundle(atomic())
    validate_positive_scoring_scope(jd, ScoringConfig())
    assert ScoringEngine().score(matching, ScoringConfig(), config_version='v1', jd_metadata=jd).final_score == 100


@pytest.mark.parametrize('scope',['MANAGEMENT_DURATION_REQUIRES_SCOPE_REVIEW','INDUSTRY_KNOWLEDGE_REQUIRES_SCOPE_REVIEW'])
def test_resolved_review_cannot_convert_unsupported_scope_to_general_experience(scope):
    item=atomic(category='experience')
    item[1].atom.unsupported_scope=scope
    matching,jd=bundle(item)
    restored=JDExtractionResult.model_validate_json(jd.model_dump_json())
    with pytest.raises(WorkflowError) as error:
        validate_positive_scoring_scope(restored,ScoringConfig())
    assert error.value.code=='UNSUPPORTED_SCORING_SCOPE'
    scores=ScoringEngine().score(matching,ScoringConfig(),config_version='v1',jd_metadata=restored)
    assert scores.final_score is None and resolve_runtime_scores(scores).final_score is None

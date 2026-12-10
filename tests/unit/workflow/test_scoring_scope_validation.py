import pytest
from app.core.exceptions import WorkflowError
from app.services.jobs.review_validation import validate_interpretation
from tests.unit.scoring.conftest import atomic, bundle, temporal


@pytest.mark.parametrize('comparator', ['EQ'])
def test_f04_ready_rejects_unsupported_experience_comparator(comparator):
    _,jd = bundle(atomic(category='experience', temporal=temporal(24,comparator,required=2)))
    with pytest.raises(WorkflowError) as error:
        validate_interpretation(jd,'jd','requirement',ready=True)
    assert error.value.code == 'EXPERIENCE_COMPARATOR_UNSUPPORTED'


@pytest.mark.parametrize('expression,items,code', [
    ('AMBIGUOUS',[atomic()], 'AMBIGUOUS_REQUIREMENT'),
])
def test_f04_ready_rejects_unsupported_structure(expression,items,code):
    _,jd = bundle(*items,expression=expression)
    validate_interpretation(jd,'jd','requirement',ready=False)
    with pytest.raises(WorkflowError) as error:
        validate_interpretation(jd,'jd','requirement',ready=True)
    assert error.value.code == code


def test_f04_ready_accepts_separate_categories_in_jd_summary():
    from app.domain.requirement import RequirementExpression
    _, jd = bundle(atomic('tech'), atomic('cert', category='certification'))
    jd.requirement_tree = RequirementExpression(type='ALL_OF',
        children=[clause.expression for clause in jd.requirement_clauses])
    validate_interpretation(jd, 'jd', 'requirement', ready=True)


def test_f04_ready_accepts_mixed_category_conjunction():
    _, jd = bundle(atomic('tech'), atomic('soft', category='soft_skill'), expression='ALL_OF')
    validate_interpretation(jd, 'jd', 'requirement', ready=True)


@pytest.mark.parametrize('kind', ['ALL_OF', 'ANY_OF'])
def test_benchmark_excludes_unknown_target_without_changing_source(kind):
    from app.services.jd_extractor.automatic_policy import benchmark_scoring_projection

    _, jd = bundle(atomic('tech'), atomic('unknown'), expression=kind)
    jd.mentions[1].concept_id = None
    projected, audit = benchmark_scoring_projection(jd)
    assert jd.requirement_clauses[0].expression.type == kind
    assert audit['retained_active_atoms'] == (1 if kind == 'ALL_OF' else 0)
    assert 'unknown' in audit['exclusions'][0]['excluded_atom_ids']
    assert audit['exclusions'][0]['blocker_by_atom'] == {'unknown': 'CUSTOM_REVIEW_REQUIRED'}


def test_f04_ready_accepts_cross_category_choice():
    _, jd = bundle(atomic('tech'), atomic('cert', category='certification'), expression='ANY_OF')
    validate_interpretation(jd, 'jd', 'requirement', ready=True)


@pytest.mark.parametrize('category,code', [
    ('technical', 'ATOM_ENTITY_ASSOCIATION_UNSPECIFIED'),
    ('language', 'LANGUAGE_PROFICIENCY_POLICY_UNSPECIFIED'),
])
def test_f04_gate_rejects_missing_scoring_target(category, code):
    from app.domain.requirement import NumericConstraint
    from app.domain.scoring import ScoringConfig
    from app.services.jobs.review_validation import validate_positive_scoring_scope

    _, jd = bundle(atomic(category=category))
    atom = jd.requirement_atoms[0]
    if category == 'technical':
        atom.mention_ids = []
    else:
        atom.numeric_constraint = NumericConstraint(comparator='GTE', value=5, unit='score')
    with pytest.raises(WorkflowError) as error:
        validate_positive_scoring_scope(jd, ScoringConfig())
    assert error.value.code == code


@pytest.mark.parametrize('warnings,expected', [
    ([], 0),
    (['SEMANTIC_UNAVAILABLE'], None),
    # Decision 13/11/2026 (docs/audit/SCORING_EVIDENCE_FLOOR_20261113.md): missing
    # concept evidence of a valid criterion is a lower bound 0 kept in the
    # denominator; only independent technical failures stay unscored.
    (['UNRESOLVED_CONCEPT_EVIDENCE'], 0),
])
def test_skill_duration_evidence_floor_preserves_technical_failure(warnings, expected):
    from app.domain.scoring import ScoringConfig
    from app.domain.requirement import NumericConstraint
    from app.services.processing.engine_pipeline import resolve_runtime_scores
    from app.services.scoring import ScoringEngine

    item = atomic(authority='GROUP', warnings=['DURATION_NOT_VERIFIED', *warnings])
    item[1].atom.skill_duration = NumericConstraint(comparator='GTE', value=5, unit='years')
    draft, jd = bundle(item)
    validate_interpretation(jd, 'jd', 'requirement', ready=True)
    scores = resolve_runtime_scores(ScoringEngine().score(draft, ScoringConfig(), config_version='test', jd_metadata=jd))
    assert scores.final_score == expected
    assert scores.requirement_scores[0].importance_weight == 2
    assert scores.requirement_scores[0].inputs.get('evidence_lower_bound', False) == (expected == 0)


@pytest.mark.parametrize('comparator,minimum', [('LT', 1), ('LTE', 1), ('GTE', 0), ('BETWEEN', 0)])
def test_f04_ready_accepts_user_approved_experience_bounds(comparator,minimum):
    _,jd = bundle(atomic(category='experience', temporal=temporal(0,comparator,required=minimum,upper=5 if comparator=='BETWEEN' else None)))
    validate_interpretation(jd,'jd','requirement',ready=True)


def test_f04_ready_rejects_day_experience_requirement():
    _, jd = bundle(atomic(category='experience', temporal=temporal(24)))
    jd.requirement_atoms[0].experience_constraint.duration.unit = 'DAY'
    with pytest.raises(WorkflowError) as error:
        validate_interpretation(jd, 'jd', 'requirement', ready=True)
    assert error.value.code == 'EXPERIENCE_UNIT_UNSUPPORTED'

def test_f04_ready_rejects_empty_scoring_scope():
    from app.domain.requirement import JDExtractionResult
    empty = JDExtractionResult(document_id='jd', taxonomy_version='fixture', extractor_version='fixture')
    with pytest.raises(WorkflowError) as error:
        validate_interpretation(empty, 'jd', '', ready=True)
    assert error.value.code == 'NO_POSITIVE_SCORING_CRITERIA'


@pytest.mark.parametrize('config,code', [
    ({'importance_weights': {'high': 0, 'normal': 0, 'low': 0}}, 'ZERO_IMPORTANCE_DENOMINATOR'),
    ({'category_weights': {'technical': 0, 'experience': 1, 'education': 0, 'soft_skill': 0, 'language': 0, 'certification': 0}}, 'NO_POSITIVE_SCORING_CRITERIA'),
])
def test_f04_rejects_config_without_positive_jd_scope(config, code):
    from app.domain.scoring import ScoringConfig
    from app.services.jobs.review_validation import validate_positive_scoring_scope
    _, jd = bundle(atomic())
    with pytest.raises(WorkflowError) as error:
        validate_positive_scoring_scope(jd, ScoringConfig(**config))
    assert error.value.code == code

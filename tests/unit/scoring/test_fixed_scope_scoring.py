from decimal import Decimal
import pytest

from app.domain.scoring import ScoringConfig
from app.services.processing.engine_pipeline import resolve_runtime_scores
from app.services.matching.language import LanguageTable
from app.domain.requirement import NumericConstraint
from .conftest import atomic, score, temporal


@pytest.mark.parametrize('known,expected', [(0, 0), (12, Decimal('.5')), (30, 1)])
def test_f04_partial_experience_uses_known_lower_bound(known, expected):
    raw = score(atomic('tech'), atomic('exp', category='experience', temporal=temporal(known, required=2, complete=False)))
    resolved = resolve_runtime_scores(raw)
    experience = next(u for u in resolved.requirement_scores if u.category == 'experience')
    assert experience.score == expected
    assert 'excluded_from_total' not in experience.inputs
    assert {c.category.value for c in resolved.category_scores if c.active} == {'technical', 'experience'}


def test_f04_unknown_skill_keeps_conjunction_denominator():
    result = resolve_runtime_scores(score(atomic('known'), atomic('unknown', status='UNKNOWN', assertion='UNKNOWN'), expression='ALL_OF'))
    assert result.requirement_scores[0].score == Decimal('.5')
    assert result.final_score == 50
    assert result.requirement_scores[0].children[1].score == 0


@pytest.mark.parametrize('diagnostic', ['TEMPORAL_METADATA_MISSING', 'ROLE_WEIGHTS_CHANGED_REQUIRES_LIFECYCLE_POLICY', 'SEMANTIC_SPECIFIC_FORMULA_UNDEFINED'])
def test_f04_technical_failure_never_removes_criterion(diagnostic):
    raw = score(atomic('tech'), atomic('exp', category='experience', temporal=temporal(24, required=2)))
    experience = next(u for u in raw.requirement_scores if u.category == 'experience')
    experience.score = None
    experience.diagnostics = [diagnostic]
    resolved = resolve_runtime_scores(raw)
    assert resolved.final_score is None
    assert {c.category.value for c in resolved.category_scores if c.active} == {'technical', 'experience'}
    assert 'SCORING_INCOMPLETE' in resolved.diagnostics
    assert all('excluded_from_total' not in u.inputs for u in resolved.requirement_scores)
    assert resolve_runtime_scores(resolved) == resolved


def test_f04_semantic_provider_failure_is_not_missing_evidence_zero():
    result = resolve_runtime_scores(score(atomic(status='UNKNOWN', assertion='UNKNOWN', warnings=['SEMANTIC_UNAVAILABLE'])))
    assert result.final_score is None
    assert result.requirement_scores[0].score is None


def test_f04_cross_category_or_uses_winning_category():
    raw = score(atomic('skill'), atomic('cert', category='certification', assertion='OBTAINED'), expression='ANY_OF')
    assert raw.requirement_scores[0].category == 'technical'
    assert resolve_runtime_scores(raw).final_score == 100


def test_f04_missing_supported_language_mapping_is_technical():
    data = dict(version='fixture', status='PUBLISHED', source='fixture', provenance={'scope':['IELTS_OVERALL','TOEIC_LISTENING_READING_TOTAL']}, mappings=[
        dict(test_name='IELTS_OVERALL', min_score=5.5, max_score=6.5, cefr_level='B2')])
    status, detail = LanguageTable(data).compare('TOEIC_LISTENING_READING_TOTAL',800,'IELTS_OVERALL',NumericConstraint(comparator='GTE',value=6))
    raw = score(atomic(category='language',status=status,comparisons=[detail]))
    result = resolve_runtime_scores(raw)
    assert result.requirement_scores[0].score is None
    assert 'LANGUAGE_CONVERSION_MAPPING_UNAVAILABLE' in result.requirement_scores[0].diagnostics
    assert result.final_score is None


def test_f04_missing_numeric_language_evidence_is_zero():
    result = resolve_runtime_scores(score(atomic(category='language', status='UNKNOWN', primary=False, warnings=['NUMERIC_LANGUAGE_EVIDENCE_MISSING'])))
    assert result.requirement_scores[0].score == 0
    assert result.final_score == 0

def test_f04_temporal_provider_failure_is_technical():
    frozen = temporal(12, required=2, complete=False)
    frozen.warnings.append('SEMANTIC_UNAVAILABLE')
    result = resolve_runtime_scores(score(atomic(category='experience', temporal=frozen)))
    assert result.final_score is None
    assert 'TEMPORAL_ROLE_PROVIDER_UNAVAILABLE' in result.requirement_scores[0].diagnostics


def test_f04_education_unknown_component_keeps_component_denominator():
    result = resolve_runtime_scores(score(
        atomic('degree', category='education', entity_type='DEGREE'),
        atomic('major', category='education', entity_type='MAJOR', status='UNKNOWN', assertion='UNKNOWN'),
    ))
    education = next(c for c in result.category_scores if c.category == 'education')
    assert education.component_scores == {'degree': 1, 'major': 0}
    assert education.score == Decimal('.4')
    assert result.final_score == 40


def test_f04_education_same_component_or_keeps_static_scope_when_unknown():
    result = resolve_runtime_scores(score(
        atomic('first', category='education', entity_type='DEGREE'),
        atomic('second', category='education', entity_type='DEGREE', status='UNKNOWN', assertion='UNKNOWN'),
        expression='ANY_OF',
    ))
    assert result.requirement_scores[0].education_component == 'degree'
    assert result.final_score == 100

@pytest.mark.parametrize('warning', ['MIXED_DATE_PRECISION_UNDEFINED', 'PRESENT_PARTIAL_YEAR_UNDEFINED'])
def test_f04_unsupported_temporal_interval_is_not_evidence_zero(warning):
    frozen = temporal(12, required=2, complete=False)
    frozen.warnings.append(warning)
    result = resolve_runtime_scores(score(atomic(category='experience', temporal=frozen)))
    assert result.final_score is None
    assert result.requirement_scores[0].score is None
    assert 'KNOWN_EXPERIENCE_DURATION_UNAVAILABLE' in result.requirement_scores[0].diagnostics

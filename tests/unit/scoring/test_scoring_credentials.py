from decimal import Decimal
import pytest

from app.domain.scoring import ScoringConfig
from .conftest import atomic, bundle, score
from app.services.scoring import ScoringEngine


@pytest.mark.parametrize('authority,assertion,status,expected', [
    ('EXACT', 'OBTAINED', 'SATISFIED', '1'), ('ALIAS', 'OBTAINED', 'SATISFIED', '1'),
    ('GROUP', 'OBTAINED', 'UNKNOWN', '.8'), ('SEMANTIC', 'OBTAINED', 'UNKNOWN', '.8'),
    ('EXACT', 'PREPARING', 'PARTIAL', '.6'), ('ALIAS', 'PREPARING', 'PARTIAL', '.6'),
    ('GROUP', 'PREPARING', 'PARTIAL', '.25'), ('SEMANTIC', 'PREPARING', 'PARTIAL', '.25'),
])
def test_certification_config_matrix(authority, assertion, status, expected):
    result = score(atomic(category='certification', authority=authority, assertion=assertion, status=status)).requirement_scores[0]
    assert result.score == Decimal(expected)


def test_custom_certification_and_conflict():
    item = atomic(category='certification', assertion='PREPARING', status='PARTIAL')
    assert score(item, config=ScoringConfig(certification_weights={'exact_preparing': .3})).requirement_scores[0].score == Decimal('.3')
    item[1].warnings.append('CERTIFICATION_ASSERTION_CONFLICT')
    assert score(item).requirement_scores[0].score is None


@pytest.mark.parametrize('authority,status,expected', [('EXACT', 'SATISFIED', 1), ('ORDINAL', 'SATISFIED', 1), ('ORDINAL', 'MISSING', 0)])
def test_degree_ordinal_decision(authority, status, expected):
    result = score(atomic(category='education', authority=authority, assertion='OBTAINED', status=status)).requirement_scores[0]
    assert result.score == expected


@pytest.mark.parametrize('authority', ['EXACT', 'ALIAS', 'GROUP', 'SEMANTIC'])
def test_major_authority_full(authority):
    result = score(atomic(category='education', entity_type='MAJOR', authority=authority, assertion='OBTAINED')).requirement_scores[0]
    assert result.score == 1


def test_education_independent_components_and_custom_weights():
    degree = atomic('degree', category='education', authority='ORDINAL', status='MISSING')
    major = atomic('major', category='education', entity_type='MAJOR', authority='GROUP')
    result = score(degree, major)
    education = next(c for c in result.category_scores if c.category == 'education')
    assert education.score == Decimal('.6')
    assert education.component_scores == {'degree': 0, 'major': 1}
    custom = score(degree, major, config=ScoringConfig(education_weights={'degree': .2, 'major': .8}))
    assert next(c for c in custom.category_scores if c.category == 'education').score == Decimal('.8')


@pytest.mark.parametrize('entity_type', ['DEGREE', 'MAJOR'])
def test_only_active_education_component_has_full_weight(entity_type):
    result = score(atomic(category='education', entity_type=entity_type))
    assert next(c for c in result.category_scores if c.category == 'education').score == 1


def test_education_unknown_and_missing_type_do_not_guess():
    item = atomic(category='education', status='UNKNOWN', assertion='STUDYING')
    assert score(item).requirement_scores[0].score is None
    draft, _ = bundle(atomic(category='education'))
    assert ScoringEngine().score(draft, ScoringConfig(), config_version='v1').requirement_scores[0].score is None


@pytest.mark.parametrize('comparison', [
    {'method': 'SAME_TEST', 'source_test': 'IELTS', 'source_score': 6.5, 'required_score': 6, 'comparator': 'GTE'},
    {'source_test': 'TOEIC', 'source_score': 800, 'required_test': 'IELTS', 'required_score': 6,
     'candidate_cefr': 'B2', 'required_cefr': 'B2', 'conversion_version': 'fixture-only'},
])
def test_language_trusted_result_no_reconversion(comparison):
    draft, jd = bundle(atomic(category='language', comparisons=[comparison]))
    draft.language_conversion_version = 'fixture-only'
    result = ScoringEngine().score(draft, ScoringConfig(), config_version='v1', jd_metadata=jd)
    assert result.requirement_scores[0].score == 1
    assert result.language_conversion_version == 'fixture-only'
    assert result.requirement_scores[0].inputs['language_comparisons'] == [comparison]


@pytest.mark.parametrize('warning', ['NUMERIC_LANGUAGE_EVIDENCE_MISSING'])
def test_language_no_trusted_numeric_evidence_zero(warning):
    result = score(atomic(category='language', status='UNKNOWN', warnings=[warning])).requirement_scores[0]
    assert result.score == 0


def test_missing_cefr_mapping_is_technical_failure():
    result = score(atomic(category='language', status='UNKNOWN', comparisons=[{'candidate_cefr': None, 'required_cefr': 'B2'}])).requirement_scores[0]
    assert result.score is None
    assert 'LANGUAGE_CONVERSION_MAPPING_UNAVAILABLE' in result.diagnostics
    unavailable = score(atomic(category='language', status='UNKNOWN', warnings=['TRUSTED_LANGUAGE_CONVERSION_UNAVAILABLE'])).requirement_scores[0]
    assert unavailable.score is None
    assert 'LANGUAGE_CONVERSION_MAPPING_UNAVAILABLE' in unavailable.diagnostics
    generic = score(atomic(category='language', status='UNKNOWN', warnings=['LANGUAGE_PROFICIENCY_POLICY_UNSPECIFIED'])).requirement_scores[0]
    assert generic.score is None

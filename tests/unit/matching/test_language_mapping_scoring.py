from datetime import date

import pytest

from app.domain.scoring import ScoringConfig
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.processing.engine_pipeline import resolve_runtime_scores
from scripts.seed_language_conversion import load_artifact
from .conftest import mention, jd_of
from .test_matching_credentials import certified


@pytest.mark.parametrize('missing_test', ['IELTS_OVERALL', 'TOEIC_LISTENING_READING_TOTAL'])
def test_approved_language_mapping_gap_blocks_real_matching_scoring(taxonomy, missing_test):
    for name in ('IELTS_OVERALL', 'TOEIC_LISTENING_READING_TOTAL'):
        identifier = 'CERTIFICATION:' + name
        taxonomy.by_id[identifier] = dict(concept_id=identifier, entity_type='CERTIFICATION',
            canonical=name, aliases=[], group=None)
    from app.domain.requirement import NumericConstraint
    jd = jd_of(mention('IELTS_OVERALL', 'CERTIFICATION'), category='language',
        numeric=NumericConstraint(comparator='GTE', value=6))
    cv = certified('TOEIC_LISTENING_READING_TOTAL', score=800)
    table = load_artifact().model_dump(mode='json')
    table['mappings'] = [row for row in table['mappings'] if not (
        row['test_name'] == missing_test and row['cefr_level'] == 'B2')]
    matching = MatchingEngine(taxonomy, language_table=table).match(jd, cv, reference_date=date(2026, 10, 7))
    assert matching.requirement_matches[0].status == 'UNKNOWN'
    scores = resolve_runtime_scores(ScoringEngine().score(matching, ScoringConfig(), config_version='1', jd_metadata=jd))
    assert scores.final_score is None
    assert 'LANGUAGE_CONVERSION_MAPPING_UNAVAILABLE' in scores.requirement_scores[0].diagnostics

@pytest.mark.parametrize('test,score,reason', [
    ('IELTS_LISTENING', 6, 'LANGUAGE_CONVERSION_UNSUPPORTED_TEST'),
    ('TOEFL', 100, 'LANGUAGE_CONVERSION_UNSUPPORTED_TEST'),
    ('IELTS_OVERALL', 5.25, 'LANGUAGE_CONVERSION_SCORE_OUT_OF_SCOPE'),
    ('TOEIC_LISTENING_READING_TOTAL', 119, 'LANGUAGE_CONVERSION_SCORE_OUT_OF_SCOPE'),
])
def test_intentional_language_limits_are_not_reported_as_lost_mapping(test, score, reason):
    from app.services.matching.language import LanguageTable
    from app.domain.requirement import NumericConstraint
    status, detail = LanguageTable(load_artifact()).compare(test, score, 'IELTS_OVERALL',
        NumericConstraint(comparator='GTE', value=6))
    assert status == 'UNKNOWN'
    assert detail['conversion_failure'] == reason


def test_conflicting_language_mapping_has_explicit_reason():
    from app.services.matching.language import LanguageTable
    from app.domain.requirement import NumericConstraint
    data = load_artifact().model_dump(mode='json')
    data['mappings'].append(dict(test_name='TOEIC_LISTENING_READING_TOTAL', min_score=800, max_score=850, cefr_level='C1'))
    status, detail = LanguageTable(data).compare('TOEIC_LISTENING_READING_TOTAL', 800, 'IELTS_OVERALL',
        NumericConstraint(comparator='GTE', value=6))
    assert status == 'UNKNOWN'
    assert detail['conversion_failure'] == 'LANGUAGE_CONVERSION_MAPPING_CONFLICT'


def test_unknown_plain_language_evidence_does_not_need_cefr_mapping(run):
    from .conftest import cv_of
    jd = jd_of(mention('English', 'LANGUAGE'), category='language')
    matching = run(jd, cv_of(mention('English', 'LANGUAGE', assertion='UNKNOWN')))
    scores = resolve_runtime_scores(ScoringEngine().score(matching, ScoringConfig(), config_version='1', jd_metadata=jd))
    assert scores.final_score == 0
    assert scores.requirement_scores[0].inputs['evidence_lower_bound']


def test_generic_test_names_use_their_approved_scale():
    """17/11/2026 LANGUAGE_TEST_NAME_SCALE_V1: taxonomy names reach the table scale (JD067/CV037)."""
    from app.services.matching.language import LanguageTable
    from app.domain.requirement import NumericConstraint
    table = LanguageTable(load_artifact())
    status, detail = table.compare('IELTS', 6.5, 'TOEIC', NumericConstraint(comparator='GTE', value=650))
    assert status == 'SATISFIED' and (detail['candidate_cefr'], detail['required_cefr']) == ('B2', 'B1')
    assert detail['source_test'] == 'IELTS_OVERALL' and detail['required_test'] == 'TOEIC_LISTENING_READING_TOTAL'
    status, _ = table.compare('IELTS', 5.0, 'TOEIC', NumericConstraint(comparator='GTE', value=800))
    assert status == 'MISSING'
    status, detail = table.compare('TOEFL', 90, 'TOEIC', NumericConstraint(comparator='GTE', value=650))
    assert status == 'UNKNOWN' and detail['conversion_failure'] == 'LANGUAGE_CONVERSION_UNSUPPORTED_TEST'

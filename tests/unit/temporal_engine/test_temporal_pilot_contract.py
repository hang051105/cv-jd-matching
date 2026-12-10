"""Structured cases; P-TIME inclusive MONTH and conservative YEAR replace old durations."""
import ast
from datetime import date
from pathlib import Path

import pytest

from app.domain.candidate import ProjectFact, CertificationFact
from app.domain.entity import CandidateMention
from app.domain.scoring import ScoringConfig
from app.services.temporal_engine import TemporalEngine
from .conftest import make_cv, requirement, value


def test_cv_be_02_project_and_internship(calculate):
    cv = make_cv(dict(type='INTERNSHIP', start='2026-01', end='2026-07'))
    cv.projects.append(ProjectFact(id='fastapi-project', name='FastAPI project',
        start_date=value('2026-01'), end_date=value('2026-05'), evidence=cv.employments[0].evidence))
    before = cv.model_dump()
    result = calculate(cv)
    assert len(result.employments) == 1
    assert result.employments[0].interval.raw_months == 7
    assert result.employments[0].weighted_months == 0 and result.relevant_months == 0
    assert cv.model_dump() == before


def test_cv_be_01_gap(calculate):
    result = calculate(make_cv(dict(start='2022-01', end='2024-01'), dict(start='2024-02', end='2026-08')))
    assert result.relevant_months == 56


def test_cv_ba_02_role_locality(calculate):
    result = calculate(make_cv(dict(role='Accounting', industry='Banking', start='2021-01', end='2023-01'),
        dict(role='BA', industry='Education', start='2023-02', end='2024-02')))
    assert result.relevant_months == 13
    assert result.segments[0].employment_ids == ['job-1']


def test_cv_da_02_precision_assertion(calculate):
    cv = make_cv(dict(start='2022', end='2024'))
    cv.mentions.append(CandidateMention(id='python', entity_type='TECHNICAL_SKILL', surface='Python',
        normalization_method='UNRESOLVED', assertion='LEARNING', evidence=cv.employments[0].evidence[0]))
    before = cv.model_dump()
    assert calculate(cv).relevant_months == 24  # YEAR_RANGE_DIFFERENCE_V1 (16/11/2026)
    assert cv.model_dump() == before and cv.employments[0].start_date.month is None


def test_cv_fs_01_concurrent_roles(calculate):
    result = calculate(make_cv(dict(role='Backend'), dict(role='Frontend')), role='Backend')
    assert result.relevant_months == 25
    assert len(result.employments) == 2


def test_cv_fs_02_overlap_and_unknown_freelance(calculate):
    cv = make_cv(dict(start='2023-01', end='2025-01'), dict(start='2024-07', end='2025-07'),
        dict(type='FREELANCE', start=None, end=None))
    result = calculate(cv)
    assert result.known_months == 31 and result.relevant_months is None
    assert result.employments[2].interval.raw_months is None


@pytest.mark.parametrize('start,end,status,months', [('2024-09', '2026-09', 'PREPARING', 24), ('2023-02', '2026-08', 'OBTAINED', 43)])
def test_cv_qa_02_and_01_no_score_or_assertion_mutation(calculate, start, end, status, months):
    cv = make_cv(dict(start=start, end=end))
    cv.mentions.append(CandidateMention(id='istqb', entity_type='CERTIFICATION', surface='ISTQB',
        normalization_method='UNRESOLVED', assertion=status, evidence=cv.employments[0].evidence[0]))
    cv.certifications.append(CertificationFact(id='certificate', certification_mention_id='istqb', status=status, evidence=cv.employments[0].evidence))
    before = cv.model_dump()
    result = calculate(cv, comparator='GT')
    assert result.relevant_months == months and cv.model_dump() == before
    assert 'score' not in type(result).model_fields


@pytest.mark.parametrize('comparator', ['GT', 'GTE', 'BETWEEN'])
def test_no_comparator_evaluation_or_input_mutation(taxonomy, comparator):
    engine = TemporalEngine(taxonomy)
    cv, (constraint, mentions), config = make_cv(dict()), requirement(comparator=comparator), ScoringConfig()
    before = (cv.model_dump(), constraint.model_dump(), config.model_dump(), [m.model_dump() for m in mentions])
    first = engine.calculate(cv, constraint, jd_mentions=mentions, jd_taxonomy_version='test-version', scoring_config=config, reference_date=date(2026, 9, 1))
    second = engine.calculate(cv, constraint, jd_mentions=mentions, jd_taxonomy_version='test-version', scoring_config=config, reference_date=date(2026, 9, 1))
    assert first == second and first.relevant_months == 25
    assert before == (cv.model_dump(), constraint.model_dump(), config.model_dump(), [m.model_dump() for m in mentions])
    assert first.requirement.duration.comparator == comparator


def test_reordering_inputs_is_deterministic(calculate):
    cv = make_cv(dict(), dict(start='2023-01', end='2025-01'))
    first = calculate(cv)
    cv.employments.reverse()
    cv.mentions.reverse()
    assert calculate(cv) == first


def test_confidence_does_not_change_temporal_duration(calculate):
    cv = make_cv(dict())
    first = calculate(cv)
    for mention in cv.mentions:
        mention.normalization_score = 0.01
        mention.evidence.extraction_confidence = 0.01
    second = calculate(cv)
    assert second.relevant_months == first.relevant_months == 25
    assert second.segments == first.segments


def test_result_is_independent_of_source_objects(calculate):
    cv = make_cv(dict())
    result = calculate(cv)
    result.employments[0].start_date.raw = 'edited DTO'
    result.employments[0].evidence[0].text = 'edited DTO'
    assert cv.employments[0].start_date.raw == '2022-01'
    assert cv.employments[0].evidence[0].text == 'BA Education'


def test_corrupt_cross_fact_reference_rejected(calculate):
    cv = make_cv(dict(), dict(role='Accounting', industry='Banking'))
    cv.employments[0].industry_mention_id = cv.employments[1].industry_mention_id
    with pytest.raises(ValueError, match='employment evidence boundary'):
        calculate(cv, industry='Banking')


def test_duplicate_identity_and_missing_reference_rejected(calculate):
    cv = make_cv(dict())
    cv.employments.append(cv.employments[0])
    with pytest.raises(ValueError, match='Duplicate employment'):
        calculate(cv)
    cv = make_cv(dict())
    cv.employments[0].role_mention_id = 'absent'
    with pytest.raises(ValueError, match='reference'):
        calculate(cv)


def test_architecture_boundary():
    root = Path(__file__).resolve().parents[3] / 'app' / 'services' / 'temporal_engine'
    assert (root / 'engine.py').exists()
    forbidden = {'fastapi', 'beanie', 'motor', 'pymongo', 'sentence_transformers', 'matching', 'cv_extractor', 'jd_extractor'}
    for path in root.glob('*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else []
            assert not any(set(name.split('.')) & forbidden for name in names)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in {'today', 'now', 'utcnow'}

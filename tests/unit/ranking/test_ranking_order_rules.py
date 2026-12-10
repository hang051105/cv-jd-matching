from decimal import Decimal

import pytest

from app.domain.scoring import ScoringConfig
from app.services.ranking import RankingEntry, RankingService
from app.services.scoring.models import ScoringDraft, CategoryScoreDraft, RequirementScoreDraft


def entry(identifier, final=90, required=80, technical='.8', experience='.5', **changes):
    scores = ScoringDraft(requirement_scores=[], category_scores=[
        CategoryScoreDraft(category=key, active=value is not None, score=value)
        for key, value in [('technical', technical), ('experience', experience)]],
        final_score=final, required_score=required, active_scoring_config_version='s1',
        scoring_config=ScoringConfig(), taxonomy_version='t1', matcher_version='m1',
        jd_extractor_version='j1', cv_extractor_version='c1', language_conversion_version=None)
    return RankingEntry(matching_result_id='m'+identifier, application_id='a'+identifier,
        submission_id=identifier, candidate_id='c'+identifier, job_version_id='job1', scores=scores, **changes)


@pytest.mark.parametrize('field,high,low', [
    ('final_score', '90', '80'), ('required_score', '85', '80'),
    ('technical', '.9', '.8'), ('experience', '.7', '.5'),
    ('final_score', '90.000000000000000002', '90.000000000000000001'),
])
def test_four_keys_descending_without_rounding(field, high, low):
    a, b = entry('z'), entry('a')
    if field in ('technical', 'experience'):
        for item, value in [(a, high), (b, low)]:
            next(c for c in item.scores.category_scores if c.category == field).score = Decimal(value)
    else:
        setattr(a.scores, field, Decimal(high))
        setattr(b.scores, field, Decimal(low))
    result = RankingService().rank([b, a])
    assert [(r.submission_id, r.rank) for r in result] == [('z', 1), ('a', 2)]


def test_competition_rank_stable_order_and_confidence_ignored():
    items = [entry('a', 95), entry('b', 90, overall_confidence=.2),
             entry('c', 90, overall_confidence=.99), entry('d', 80)]
    before = [i.model_dump() for i in items]
    expected = [('a', 1), ('b', 2), ('c', 2), ('d', 4)]
    for sequence in (items, list(reversed(items))):
        result = RankingService().rank(sequence)
        assert [(r.submission_id, r.rank) for r in result] == expected
        assert result[1].application_id == 'ab'
        assert result[1].active_scoring_config_version == 's1'
    assert before == [i.model_dump() for i in items]


def test_none_required_and_inactive_categories_are_skipped():
    items = [entry('b', required=None, technical=None, experience=None),
             entry('a', required=None, technical=None, experience=None)]
    assert [(r.submission_id, r.rank) for r in RankingService().rank(items)] == [('a', 1), ('b', 1)]
    items[1].scores.category_scores = []
    assert [r.rank for r in RankingService().rank(items)] == [1, 1]


@pytest.mark.parametrize('field', ['final_score', 'required_score', 'technical', 'experience'])
def test_mixed_missing_or_unresolved_scores_rejected(field):
    a, b = entry('a'), entry('b')
    if field in ('technical', 'experience'):
        next(c for c in b.scores.category_scores if c.category == field).score = None
    else:
        setattr(b.scores, field, None)
    with pytest.raises(ValueError):
        RankingService().rank([a, b])


def test_null_required_with_required_units_is_not_inactive():
    a = entry('a', required=None)
    a.scores.requirement_scores = [RequirementScoreDraft(requirement_id='r', path='atom:r', requiredness='REQUIRED')]
    with pytest.raises(ValueError, match='unresolved'):
        RankingService().rank([a])


@pytest.mark.parametrize('field', ['active_scoring_config_version', 'scorer_version', 'taxonomy_version', 'matcher_version', 'jd_extractor_version', 'language_conversion_version'])
def test_incompatible_versions_rejected(field):
    a, b = entry('a'), entry('b')
    setattr(b.scores, field, 'different')
    with pytest.raises(ValueError, match='Mixed scoring state'):
        RankingService().rank([a, b])


@pytest.mark.parametrize('field', ['matching_result_id', 'application_id', 'submission_id', 'candidate_id'])
def test_duplicate_current_identity_rejected(field):
    a, b = entry('a'), entry('b')
    setattr(b, field, getattr(a, field))
    with pytest.raises(ValueError, match='Duplicate current'):
        RankingService().rank([a, b])


def test_mixed_job_rejected():
    a, b = entry('a'), entry('b')
    b.job_version_id = 'job2'
    with pytest.raises(ValueError, match='JobVersion'):
        RankingService().rank([a, b])


def test_duplicate_or_invalid_inactive_category_rejected():
    a = entry('a')
    a.scores.category_scores.append(a.scores.category_scores[0].model_copy())
    with pytest.raises(ValueError, match='Duplicate category'):
        RankingService().rank([a])
    a.scores.category_scores.pop()
    a.scores.category_scores[0].active = False
    with pytest.raises(ValueError, match='Inactive'):
        RankingService().rank([a])


def test_config_change_reranks_new_scores_only():
    a, b = entry('a', 90), entry('b', 80)
    assert RankingService().rank([a, b])[0].submission_id == 'a'
    a.scores.final_score, b.scores.final_score = Decimal(70), Decimal(95)
    for item in (a, b):
        item.scores.active_scoring_config_version = 's2'
    assert RankingService().rank([a, b])[0].submission_id == 'b'
    b.scores.importance_overrides = {'requirement': 'HIGH'}
    with pytest.raises(ValueError, match='importance_overrides'):
        RankingService().rank([a, b])


def test_empty_ranking():
    assert RankingService().rank([]) == []


def test_inconsistent_effective_weights_rejected():
    a, b = entry('a'), entry('b')
    b.scores.category_scores[0].effective_weight = Decimal('.5')
    with pytest.raises(ValueError, match='effective weights'):
        RankingService().rank([a, b])

# P-TIME: fixed MONTH endpoints are inclusive (default fixture is 25 months).
from decimal import Decimal
from datetime import date

import pytest

from app.domain.scoring import ScoringConfig, RoleWeights
from app.services.temporal_engine import TemporalEngine
from .conftest import make_cv, requirement


class Semantic:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def related(self, candidate, required, *, taxonomy_version):
        self.calls.append((candidate.concept_id, required.concept_id, taxonomy_version))
        return self.answer


@pytest.mark.parametrize('method', ['EXACT', 'ALIAS'])
def test_exact_alias_authority(calculate, method):
    provider = Semantic(False)
    result = calculate(make_cv(dict(method=method)), semantic=provider)
    assert result.relevant_months == 25
    assert result.employments[0].role_relevance.authority == 'EXACT_ALIAS'
    assert not provider.calls


def test_taxonomy_group_precedes_semantic(calculate):
    provider = Semantic(True)
    result = calculate(make_cv(dict(role='Frontend')), role='Backend', semantic=provider)
    # ROLE_CREDIT_TIERS_V1 (user decision 20/11/2026): same group 0.25, related 0.5, narrower 0.7, semantic 0.25.
    assert result.relevant_months == Decimal('6.25')
    assert result.employments[0].role_relevance.authority == 'TAXONOMY'
    assert not provider.calls


def test_published_direct_related_link(taxonomy, calculate):
    taxonomy.by_id['QA']['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': 'BA'}]
    result = calculate(make_cv(dict(role='QA')))
    assert result.relevant_months == Decimal('12.5')  # related tier 0.5
    assert result.employments[0].role_relevance.reason == 'REVIEWED_RELATION'


# User policy 2026-10-28 (narrower counts fully) replaced on 20/11/2026: narrower tier 0.7.
@pytest.mark.parametrize('relation,months', [('EQUIVALENT_TO', Decimal('25')), ('SPECIALIZATION_OF', Decimal('17.5'))])
def test_reviewed_role_relation_uses_configured_authority(taxonomy, calculate, relation, months):
    taxonomy.by_id['QA']['relations'] = [{'type': relation, 'target_concept_id': 'BA'}]
    result = calculate(make_cv(dict(role='QA')))
    assert result.relevant_months == months
    assert result.employments[0].role_relevance.authority == 'TAXONOMY'


def test_reviewed_industry_specialization_is_directional(taxonomy, calculate):
    taxonomy.by_id['Education']['relations'] = [{'type': 'SPECIALIZATION_OF', 'target_concept_id': 'Banking'}]
    assert calculate(make_cv(dict(industry='Education')), industry='Banking').relevant_months == 25
    reverse = calculate(make_cv(dict(industry='Banking')), industry='Education')
    assert reverse.relevant_months is None
    assert reverse.employments[0].industry_eligible is None


def test_no_substring_or_transitive_taxonomy_inference(taxonomy, calculate):
    taxonomy.by_id['Accounting']['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': 'QA'}]
    taxonomy.by_id['QA']['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': 'BA'}]
    assert calculate(make_cv(dict(role='Accounting'))).relevant_months == 0
    unknown = calculate(make_cv(dict(role='BA specialist')))
    assert unknown.relevant_months is None


@pytest.mark.parametrize('answer,factor,months', [(True, '0.25', '6.25'), (False, '0', '0'), (None, None, None)])
def test_semantic_adapter(calculate, answer, factor, months):
    provider = Semantic(answer)
    result = calculate(make_cv(dict(role='Accounting')), semantic=provider)
    assert result.employments[0].role_relevance.factor == (Decimal(factor) if factor else None)
    assert result.relevant_months == (Decimal(months) if months else None)
    assert provider.calls == [('Accounting', 'BA', 'test-version')]


def test_custom_config_all_authorities(calculate):
    config = ScoringConfig(role_weights=RoleWeights(exact=0.9, related=0.6, same_group=0.6, semantic=0.3))
    assert calculate(make_cv(dict()), config=config).relevant_months == Decimal('22.5')
    assert calculate(make_cv(dict(role='Frontend')), role='Backend', config=config).relevant_months == Decimal('15.0')
    assert calculate(make_cv(dict(role='Accounting')), semantic=Semantic(True), config=config).relevant_months == Decimal('7.5')


def test_semantic_mapping_is_not_upgraded_to_exact(calculate):
    result = calculate(make_cv(dict(method='SEMANTIC')), semantic=Semantic(True))
    assert result.employments[0].role_relevance.authority == 'SEMANTIC'
    assert result.relevant_months == Decimal('6.25')  # semantic tier 0.25


def test_unknown_role_preserves_unknown_result(calculate):
    result = calculate(make_cv(dict(role='unlisted-role', method='UNRESOLVED')))
    assert not result.complete and result.relevant_months is None
    assert 'UNRESOLVED_ROLE' in result.warnings


def test_unrelated_roles_do_not_count(calculate):
    assert calculate(make_cv(dict(role='Accounting'))).relevant_months == 0


def test_same_fact_industry_gate(calculate):
    cv = make_cv(dict(role='BA', industry='Education'), dict(role='Accounting', industry='Banking'))
    result = calculate(cv, industry='Banking')
    assert result.known_months == 0 and result.relevant_months is None
    assert result.employments[0].industry_eligible is None
    assert result.employments[1].role_relevance.factor == 0
    assert 'INDUSTRY_RELATION_UNRESOLVED' in result.warnings
    assert not result.segments


def test_exact_industry_and_explicit_phase8_eligibility(calculate):
    assert calculate(make_cv(dict(industry='Banking')), industry='Banking').relevant_months == 25
    cv = make_cv(dict(industry='Education'))
    assert calculate(cv, industry='Banking', eligibility={'job-0': False}).relevant_months == 0
    assert calculate(cv, industry='Banking', eligibility={'job-0': True}).relevant_months == 25
    with pytest.raises(ValueError, match='Industry eligibility'):
        calculate(cv, industry='Banking', eligibility={'wrong-job': True})


def test_no_requirement_role_is_explicitly_unconstrained(calculate):
    result = calculate(make_cv(dict(role='Accounting')), role=None)
    assert result.relevant_months == 25
    assert result.employments[0].role_relevance.authority == 'UNCONSTRAINED'


def test_semantic_confidence_is_not_a_contribution(calculate):
    with pytest.raises(ValueError, match='bool or None'):
        calculate(make_cv(dict(role='Accounting')), semantic=Semantic(0.99))


def test_version_mismatch_and_pinned_snapshot(taxonomy):
    engine = TemporalEngine(taxonomy)
    cv, (constraint, mentions) = make_cv(dict()), requirement()
    taxonomy.version = 'new-version'
    taxonomy.by_id.clear()
    args = dict(jd_mentions=mentions, jd_taxonomy_version='test-version', scoring_config=ScoringConfig(), reference_date=date(2026, 9, 1))
    assert engine.calculate(cv, constraint, **args).relevant_months == 25
    cv.taxonomy_version = 'new-version'
    with pytest.raises(ValueError, match='versions'):
        engine.calculate(cv, constraint, **args)

def test_explicit_fullstack_name_counts_role_years_without_industry_gate(taxonomy):
    from app.domain.candidate import ProjectFact
    taxonomy.by_id['Full Stack Developer'] = dict(concept_id='Full Stack Developer', entity_type='ROLE', canonical='Full Stack Developer', aliases=[], group=None)
    cv = make_cv(dict(role='Full Stack Developer', start='2022-08', end='Present'), dict(role='Full Stack Developer', start='2020-07', end='2022-07'), dict(role='Full Stack Developer', type='INTERNSHIP', start='2020-01', end='2020-05'))
    cv.projects.append(ProjectFact(id='project', evidence=[cv.employments[0].evidence[0]]))
    constraint, mentions = requirement('FULLSTACK', comparator='BETWEEN')
    constraint.duration.value = 3
    constraint.duration.upper_value = 8
    mentions[0].concept_id = None
    mentions[0].normalization_method = 'UNRESOLVED'
    result = TemporalEngine(taxonomy).calculate(cv, constraint, jd_mentions=mentions, jd_taxonomy_version='test-version', scoring_config=ScoringConfig(), reference_date=date(2026,10,3))
    assert result.complete and result.relevant_months == 75
    from app.domain.requirement import RequirementAtom
    from app.services.matching.models import MatchAudit
    from app.services.scoring.models import RequirementScoreDraft
    from app.services.scoring.requirement_scorer import score_experience
    atom = RequirementAtom(id='experience', category='experience', mention_ids=[mentions[0].id], experience_constraint=constraint, evidence=[mentions[0].evidence])
    scored = score_experience(RequirementScoreDraft(requirement_id=atom.id, path='experience'), atom, MatchAudit(atom=atom, expression_type='ATOM', temporal=result), ScoringConfig())
    assert scored.score == 1
    assert result.relevant_years > 6
    assert result.employments[2].weighted_months == 0 or any(e.reason == 'INTERNSHIP_NO_PROFESSIONAL_CONTRIBUTION' for e in result.employments)
    assert all(e.industry_eligible for e in result.employments)
    gated, gated_mentions = requirement('FULLSTACK', industry='Banking')
    gated_mentions[0].concept_id = None
    gated_mentions[0].normalization_method = 'UNRESOLVED'
    blocked = TemporalEngine(taxonomy).calculate(cv, gated, jd_mentions=gated_mentions, jd_taxonomy_version='test-version', scoring_config=ScoringConfig(), reference_date=date(2026,10,3))
    assert not blocked.complete and blocked.relevant_years is None

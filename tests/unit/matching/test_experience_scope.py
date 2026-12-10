from datetime import date
from decimal import Decimal

import pytest

from app.domain.requirement import RequirementAtom, RequirementExpression
from app.domain.scoring import ScoringConfig
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.jobs.review_validation import validate_scoring_requirements
from app.core.exceptions import WorkflowError
from .conftest import mention
from .test_matching_experience import experience, jobs


def scoped_jd(kind='ALL_OF'):
    jd = experience(years=3)
    targets = [mention('Banking', 'INDUSTRY', identifier='bank'), mention('Tài chính', 'INDUSTRY', identifier='finance')]
    jd.mentions.extend(targets)
    for m in targets:
        jd.requirement_atoms.append(RequirementAtom(id='a-'+m.id, category='experience', mention_ids=[m.id], evidence=[m.evidence]))
    leaves = [RequirementExpression(type='ATOM', atom_id='a-'+m.id) for m in targets]
    jd.requirement_clauses[0].expression = RequirementExpression(type=kind,
        children=[jd.requirement_clauses[0].expression, RequirementExpression(type='ANY_OF', children=leaves)])
    return jd


def test_same_employment_must_supply_role_industry_and_years(taxonomy):
    jd = scoped_jd()
    cv = jobs(dict(industry='Banking', start='2020-01', end='2021-01'),
              dict(industry='Education', start='2021-01', end='2026-01'))
    draft = MatchingEngine(taxonomy).match(jd, cv, reference_date=date(2026,10,14))
    temporal = draft.audit['clause:clause/0'].temporal
    assert temporal.known_months == Decimal(73)
    assert draft.audit['clause:clause/0'].industry_temporal.known_months == Decimal(13)
    assert draft.audit['clause:clause/0'].industry_temporal.industry_mention_groups == [['bank', 'finance']]
    assert draft.requirement_matches[0].children[0].status != 'SATISFIED'
    scored = ScoringEngine().score(draft, ScoringConfig(), config_version='test', jd_metadata=jd)
    assert abs(scored.requirement_scores[0].score - (Decimal('.8') + Decimal('.2')*Decimal(13)/Decimal(36))) < Decimal('1e-25')
    from app.services.processing.engine_pipeline import resolve_runtime_scores
    resolved = resolve_runtime_scores(scored)
    assert resolved.requirement_scores[0].score == scored.requirement_scores[0].score


def test_legacy_or_cannot_award_full_score_for_years_alone(taxonomy):
    jd = scoped_jd('ANY_OF')
    cv = jobs(dict(start='2020-01',end='2026-01'))
    draft = MatchingEngine(taxonomy).match(jd, cv,
        reference_date=date(2026,10,14))
    assert draft.requirement_matches[0].status == 'UNKNOWN'
    scored = ScoringEngine().score(draft, ScoringConfig(), config_version='test', jd_metadata=jd)
    assert scored.requirement_scores[0].score is None
    assert 'EXPERIENCE_SCOPE_CHOICE_INVALID' in scored.requirement_scores[0].diagnostics
    from app.services.processing.engine_pipeline import resolve_runtime_scores
    resolved = resolve_runtime_scores(scored)
    assert resolved.requirement_scores[0].score is None
    assert 'winning_child_path' not in resolved.requirement_scores[0].inputs
    assert resolved.final_score is None
    # Historical frozen matches may lack the new warning. The scorer must
    # independently validate their original JD structure on an algorithm upgrade.
    draft.audit['clause:clause'].warnings.clear()
    historical = ScoringEngine().score(draft, ScoringConfig(), config_version='test', jd_metadata=jd)
    assert historical.requirement_scores[0].score is None
    from app.services.explanation import ExplanationService
    ExplanationService().explain(draft, resolved, jd=jd, cv=cv)
    with pytest.raises(WorkflowError) as error:
        validate_scoring_requirements(jd)
    assert error.value.code == 'EXPERIENCE_SCOPE_CHOICE_INVALID'


def test_valid_full_branches_remain_alternatives(taxonomy):
    from app.services.experience_scope import mixed_experience_choice
    jd = scoped_jd()
    branch = jd.requirement_clauses[0].expression
    node = RequirementExpression(type='ANY_OF', children=[branch,branch])
    assert not mixed_experience_choice(node,{a.id:a for a in jd.requirement_atoms},{m.id:m for m in jd.mentions})


def test_correct_role_years_without_industry_receives_eighty_percent(taxonomy):
    jd = scoped_jd()
    draft = MatchingEngine(taxonomy).match(jd, jobs(dict(start='2020-01',end='2026-01')),
        reference_date=date(2026,10,14))
    scored = ScoringEngine().score(draft, ScoringConfig(), config_version='test', jd_metadata=jd)
    assert scored.requirement_scores[0].score == Decimal('.8')
    components = scored.requirement_scores[0].children[0].inputs['experience_components']
    assert components['industry_status'] == 'NOT_VERIFIED'
    assert components['role_duration_score'] == '1'

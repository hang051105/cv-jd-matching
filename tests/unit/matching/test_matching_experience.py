from datetime import date

import pytest

from app.domain.candidate import EmploymentFact
from app.domain.common import DateValue
from app.domain.requirement import ExperienceConstraint, NumericConstraint
from app.domain.scoring import ScoringConfig
from app.services.matching import MatchingEngine
from app.services.temporal_engine import TemporalEngine
from .conftest import mention, cv_of, jd_of, VERSION


def month(raw):
    if raw is None:
        return None
    parts = list(map(int, raw.split('-')))
    return DateValue(raw=raw, year=parts[0], month=parts[1],
        day=parts[2] if len(parts)==3 else None, precision='DAY' if len(parts)==3 else 'MONTH')


def jobs(*specs):
    cv = cv_of()
    for i, spec in enumerate(specs):
        role = mention(spec.get('role', 'BA'), 'ROLE', identifier=f'role-{i}', assertion='UNKNOWN', offset=i * 100)
        industry = mention(spec.get('industry', 'Education'), 'INDUSTRY', identifier=f'industry-{i}', assertion='UNKNOWN', offset=i * 100 + 40)
        cv.mentions.extend([role, industry])
        cv.employments.append(EmploymentFact(id=f'job-{i}', role_mention_id=role.id, industry_mention_id=industry.id,
            employment_type=spec.get('type', 'FULL_TIME'), start_date=month(spec.get('start', '2024-01')),
            end_date=month(spec.get('end', '2026-01')), evidence=[role.evidence, industry.evidence]))
    return cv


def experience(comparator='GTE', years=2, role='BA', industry=None):
    target = mention(role, 'ROLE', identifier='jd-role')
    constraint = ExperienceConstraint(role_mention_id=target.id,
        duration=NumericConstraint(comparator=comparator, value=years, unit='years', upper_value=years + 1 if comparator == 'BETWEEN' else None))
    jd = jd_of(target, category='experience', experience=constraint)
    if industry:
        m = mention(industry, 'INDUSTRY', identifier='jd-industry')
        jd.mentions.append(m)
        jd.requirement_atoms[0].experience_constraint.industry_mention_id = m.id
    return jd


@pytest.mark.parametrize('comparator,required,status', [('GTE', 2, 'SATISFIED'), ('GTE', 3, 'PARTIAL'),
    ('GT', 2, 'PARTIAL'), ('GT', 1, 'SATISFIED'), ('EQ', 2, 'SATISFIED'), ('LT', 3, 'SATISFIED'),
    ('LTE', 2, 'SATISFIED'), ('LT', 2, 'MISSING')])
def test_experience_comparators_without_scores(run, comparator, required, status):
    # Exact DAY endpoints isolate comparator boundaries from inclusive MONTH policy.
    result = run(experience(comparator, required), jobs(dict(start='2024-01-01',end='2026-01-01')))
    assert result.requirement_matches[0].status == status
    assert result.requirement_matches[0].experience_breakdown.relevant_years == 2
    assert 'score' not in type(result).model_fields


def test_jd_range_enforces_user_approved_upper_bound(run):
    jd = experience('BETWEEN', 1)
    before = jd.model_dump()
    result = run(jd, jobs(dict(start='2023-01', end='2026-01')))
    assert result.requirement_matches[0].status == 'MISSING'
    assert jd.model_dump() == before


def test_no_employment_is_missing(run):
    assert run(experience(), cv_of()).requirement_matches[0].status == 'MISSING'


@pytest.mark.parametrize('spec', [dict(type='FREELANCE', start=None, end=None), dict(type='UNKNOWN')])
def test_missing_dates_use_floor_but_unknown_contribution_stays_unresolved(run, spec):
    result = run(experience(), jobs(spec))
    assert result.requirement_matches[0].status == ('PARTIAL' if spec.get('start','known') is None else 'UNKNOWN')
    assert result.requirement_matches[0].experience_breakdown.relevant_years is None


def test_known_lower_bound_can_prove_minimum_but_not_upper_bound(run):
    cv = jobs(dict(start='2024-01-01',end='2026-01-01'), dict(type='FREELANCE', start=None, end=None))
    assert run(experience('GTE', 2), cv).requirement_matches[0].status == 'SATISFIED'
    assert run(experience('GT', 2), cv).requirement_matches[0].status == 'PARTIAL'
    assert run(experience('LTE', 3), cv).requirement_matches[0].status == 'UNKNOWN'


def test_cv_be_02_skills_still_match_without_professional_years(run):
    cv = jobs(dict(type='INTERNSHIP', start='2026-01', end='2026-07'))
    skill = mention('FastAPI', assertion='USED', offset=100)
    project_cv = cv_of(skill)
    cv.mentions.extend(project_cv.mentions)
    cv.projects.extend(project_cv.projects)
    assert run(experience('GTE', 1), cv).requirement_matches[0].status == 'MISSING'
    assert run(jd_of(mention('FastAPI')), cv).requirement_matches[0].status == 'SATISFIED'


def test_cv_be_01_inclusive_months_consumed_from_temporal(run):
    result = run(experience('GTE', 4), jobs(dict(start='2022-01', end='2024-01'), dict(start='2024-02', end='2026-08')))
    assert result.audit['clause:clause'].temporal.relevant_months == 56
    assert result.requirement_matches[0].status == 'SATISFIED'


def test_cv_ba_02_not_36_months_or_cross_industry(run):
    cv = jobs(dict(role='Accounting', industry='Banking', start='2021-01', end='2023-01'),
        dict(role='BA', industry='Education', start='2023-02', end='2024-02'))
    result = run(experience('GTE', 2), cv)
    assert result.requirement_matches[0].status == 'PARTIAL'
    assert result.audit['clause:clause'].temporal.relevant_months == 13
    cross = run(experience('GTE', 1, industry='Banking'), cv)
    assert cross.requirement_matches[0].status == 'PARTIAL'
    assert cross.audit['clause:clause'].temporal.known_months == 13
    assert cross.audit['clause:clause'].industry_temporal.known_months == 0


def test_cv_fs_01_and_02_overlap(run):
    concurrent = run(experience('GTE', 3, role='Backend'), jobs(dict(role='Backend'), dict(role='Frontend')))
    assert concurrent.audit['clause:clause'].temporal.relevant_months == 25
    cv = jobs(dict(start='2023-01', end='2025-01'), dict(start='2024-07', end='2025-07'),
        dict(type='FREELANCE', start=None, end=None))
    overlap = run(experience('GTE', 3), cv)
    assert overlap.audit['clause:clause'].temporal.known_months == 31
    assert overlap.requirement_matches[0].status == 'PARTIAL'


@pytest.mark.parametrize('start,end,months,status', [('2024-09', '2026-09', 24, 'PARTIAL'), ('2023-02', '2026-08', 43, 'SATISFIED')])
def test_cv_qa_02_and_01(run, start, end, months, status):
    result = run(experience('GT', 2), jobs(dict(start=start, end=end)))
    assert result.audit['clause:clause'].temporal.relevant_months == months
    assert result.requirement_matches[0].status == status


def test_temporal_is_called_once_and_consumed(taxonomy):
    cv, jd = jobs(dict()), experience()
    temporal = TemporalEngine(taxonomy)

    class Spy:
        calls = 0

        def calculate(self, *args, **kwargs):
            self.calls += 1
            return temporal.calculate(*args, **kwargs)

    spy = Spy()
    result = MatchingEngine(taxonomy, temporal=spy).match(jd, cv, reference_date=date(2026, 9, 1), scoring_config=ScoringConfig())
    assert spy.calls == 1 and result.requirement_matches[0].status == 'SATISFIED'

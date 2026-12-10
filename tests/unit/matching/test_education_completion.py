"""Decision 13/11/2026: an education with no completion cue is completed when its
stated end date is before the reference date (reference date in `run`: 2026-09-01)."""
import pytest

from app.domain.candidate import EducationFact
from app.domain.common import DateValue
from .conftest import mention, cv_of, jd_of


def educated(end, assertion='UNKNOWN', degree='Đại học', major='Tài chính'):
    d, m = mention(degree, 'DEGREE', assertion=assertion), mention(major, 'MAJOR', assertion=assertion, offset=50)
    cv = cv_of(d, m)
    cv.educations.append(EducationFact(id='edu', degree_mention_id=d.id, major_mention_id=m.id,
        assertion=assertion, end_date=end, evidence=[d.evidence, m.evidence]))
    return cv


def year(value, month=None):
    return DateValue(raw=f'{month}/{value}' if month else str(value), year=value, month=month,
                     precision='MONTH' if month else 'YEAR')


@pytest.mark.parametrize('end,status', [
    (year(2024), 'SATISFIED'),            # past year → completed
    (year(2026, 6), 'SATISFIED'),         # past month in the reference year
    (year(2026), 'SATISFIED'),            # year-only in the reference year → final year at most
    (year(2027), 'SATISFIED'),            # expected next year → final-year student
    (year(2026, 12), 'SATISFIED'),
    (year(2029), 'UNKNOWN'),              # several years left → still studying
    (None, 'UNKNOWN'),                    # no date, no cue
])
def test_degree_completion_from_end_date(run, end, status):
    result = run(jd_of(mention('Đại học', 'DEGREE'), category='education'), educated(end))
    assert result.requirement_matches[0].status == status


def test_major_completion_from_end_date(run):
    result = run(jd_of(mention('Tài chính', 'MAJOR'), category='education'), educated(year(2024)))
    assert result.requirement_matches[0].status == 'SATISFIED'


def test_explicit_studying_cue_wins_over_past_end_date(run):
    result = run(jd_of(mention('Đại học', 'DEGREE'), category='education'), educated(year(2024), assertion='STUDYING'))
    assert result.requirement_matches[0].status == 'UNKNOWN'


def test_lower_degree_with_past_end_date_is_missing(run):
    result = run(jd_of(mention('Đại học', 'DEGREE'), category='education'), educated(year(2024), degree='Cao đẳng'))
    assert result.requirement_matches[0].status == 'MISSING'



# Decision 13/11/2026: a final-year student meets the education requirement
# (reference date in `run`: 2026-09-01).
@pytest.mark.parametrize('end,status', [
    (year(2027), 'SATISFIED'),        # expected next year → final year
    (year(2027, 6), 'SATISFIED'),     # within 12 months
    (year(2028), 'UNKNOWN'),          # two years left → not final year
    (year(2028, 3), 'UNKNOWN'),
])
def test_final_year_student_meets_degree(run, end, status):
    result = run(jd_of(mention('Đại học', 'DEGREE'), category='education'), educated(end, assertion='STUDYING'))
    assert result.requirement_matches[0].status == status


def test_final_year_student_meets_major(run):
    result = run(jd_of(mention('Tài chính', 'MAJOR'), category='education'), educated(year(2027), assertion='STUDYING'))
    assert result.requirement_matches[0].status == 'SATISFIED'


def test_studying_without_end_date_is_not_proven_final_year(run):
    # Not a final-year pass; the 40% unknown-year credit applies instead.
    result = run(jd_of(mention('Đại học', 'DEGREE'), category='education'), educated(None, assertion='STUDYING'))
    assert result.requirement_matches[0].status == 'PARTIAL'


def test_final_year_student_with_lower_degree_is_still_missing(run):
    result = run(jd_of(mention('Đại học', 'DEGREE'), category='education'),
                 educated(year(2027), assertion='STUDYING', degree='Cao đẳng'))
    assert result.requirement_matches[0].status == 'MISSING'


# Decision 13/11/2026: still studying, study year undeterminable, correct major → 40%.
def test_studying_unknown_year_with_correct_major_is_partial(run):
    result = run(jd_of(mention('Tài chính', 'MAJOR'), category='education'), educated(None, assertion='STUDYING'))
    assert result.requirement_matches[0].status == 'PARTIAL'
    assert 'EDUCATION_STUDYING_UNKNOWN_YEAR_V1' in result.audit['clause:clause'].warnings


def test_studying_unknown_year_with_wrong_major_gets_no_partial(run):
    result = run(jd_of(mention('Tài chính', 'MAJOR'), category='education'),
                 educated(None, assertion='STUDYING', major='Công nghệ thông tin'))
    assert result.requirement_matches[0].status != 'PARTIAL'

import pytest
from app.domain.common import DatePrecision
from app.services.cv_extractor.dates import parse_date, item_dates


@pytest.mark.parametrize('raw', ['03/2019', 'Mar 2019', 'T3/2019', 'Tháng 3/2019', '03.2019'])
def test_cv_d01_d02_month_formats_preserve_literal(raw):
    value = parse_date(raw)
    assert (value.year, value.month, value.precision, value.raw) == (2019, 3, DatePrecision.MONTH, raw)


@pytest.mark.parametrize('raw,precision', [('01/01/2020', 'DAY'), ('12/12/2020', 'DAY'), ('01/02/2020', 'UNKNOWN'), ('31/02/2020', 'UNKNOWN'), ('29/02/2020', 'DAY'), ('29/02/2019', 'UNKNOWN')])
def test_cv_d03_d04_calendar_and_locale(raw, precision):
    assert parse_date(raw).precision.value == precision
    assert parse_date(raw).raw == raw


@pytest.mark.parametrize('marker', ['nay', 'Hiện tại', 'Present'])
def test_cv_d05_present_stays_literal(marker):
    start, end, uncertain = item_dates('2019 – ' + marker)
    assert start.precision == DatePrecision.YEAR
    assert end.is_present and end.raw == marker
    assert not uncertain


@pytest.mark.parametrize('dates', ['T3/2019 – T6/2022', 'Tháng 3/2019 – Tháng 6/2022', '03.2019 – 06.2022'])
def test_cv_d02_month_dates_do_not_create_empty_jobs(extract, dates):
    result = extract('Experience\nBackend Developer - Công ty ABC\n' + dates + '\nBuilt Python services')
    assert len(result.employments) == 1
    assert result.employments[0].start_date.month == 3
    assert result.employments[0].end_date.month == 6


@pytest.mark.parametrize('separator', ['-', '–', '—', '|', 'at', 'tại', ','])
def test_cv_t01_t02_t03_headers_and_offsets(extract, separator):
    header = 'Backend Developer' + (', ' if separator == ',' else ' ' + separator + ' ') + 'ABC Corp (Freelance)'
    result = extract('Experience\n' + header + '\n03/2019 – 06/2022\nBuilt Python services')
    assert len(result.employments) == 1
    fact = result.employments[0]
    assert (fact.position_raw, fact.company) == ('Backend Developer', 'ABC Corp')
    assert fact.employment_type.value == 'FREELANCE'
    role = next(m for m in result.mentions if m.id == fact.role_mention_id)
    assert role.evidence.text == 'Backend Developer'


@pytest.mark.parametrize('separator', [' | ', ' - ', ' – ', ' '])
def test_cv_t04_date_prefix_not_position(extract, separator):
    result = extract('Experience\n03/2019 – 06/2022' + separator + 'Backend Developer\nBuilt Python services')
    assert len(result.employments) == 1
    assert result.employments[0].position_raw == 'Backend Developer'


def test_cv_t05_action_delimiters_and_company_line(extract):
    result = extract('Experience\nBackend Developer\nABC Technologies\n03/2019 – 06/2022\nBuilt Python services at Example Company - deployed Docker')
    assert len(result.employments) == 1
    assert result.employments[0].company == 'ABC Technologies'
    assert {'Python', 'Docker'} <= {m.surface for m in result.mentions}


def test_cv_d06_locality_and_unknown_diagnostic(extract):
    result = extract('Experience\nBackend Developer - Alpha Corp\n01/02/2020 – 31/02/2021\nBuilt Python services\nFrontend Developer - Beta Corp\n03/2019 – 06/2022\nBuilt React services')
    assert len(result.employments) == 2
    first, second = result.employments
    assert first.review_required and first.start_date.precision == DatePrecision.UNKNOWN
    assert second.start_date.raw == '03/2019' and not second.review_required
    assert item_dates('2019 – 2020 and 2021 – 2022') == (None, None, True)


def test_cv_d06_second_bare_range_is_uncertain_without_inventing_job(extract):
    result=extract('Experience\nBackend Developer\n2019 – 2020\n2021 – 2022\nTech stack: Python')
    assert len(result.employments)==1
    fact=result.employments[0]
    assert fact.start_date is None and fact.end_date is None and fact.review_required
    assert any(r.message=='AMBIGUOUS_DATE_RANGE' for r in result.review_items)


def test_cv_d06_date_first_next_job_and_unsupported_range_control(extract):
    result=extract('Experience\nBackend Developer\n2019 – 2020\nTech stack: Python\n2021 – 2022\nFrontend Developer\nTech stack: React')
    assert len(result.employments)==2
    assert result.employments[1].start_date.raw=='2021'
    unsupported=extract('Experience\nBackend Developer\nQ1/2019 – Q3/2022\nTech stack: Python')
    assert len(unsupported.employments)==1 and unsupported.employments[0].review_required
    assert unsupported.employments[0].start_date is None
    assert item_dates('Built features in 2019 and maintained them in 2020')==(None,None,False)

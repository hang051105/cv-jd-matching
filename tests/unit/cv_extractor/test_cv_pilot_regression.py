"""Minimal README regression situations, not reconstructed full pilot documents."""


def mentions(result):
    return {m.id: m for m in result.mentions}


def test_cv_fe_02(extract):
    result = extract('Experience\nFrontend Developer — Java Solutions\n01/2022–06/2024\nUsed Vue.js and JavaScript\nĐang học React\nChưa có kinh nghiệm Angular')
    assert {m.surface: m.assertion.value for m in result.mentions if m.entity_type == 'TECHNICAL_SKILL'} == {
        'Vue.js': 'USED', 'JavaScript': 'USED', 'React': 'LEARNING', 'Angular': 'NEGATED'}
    assert result.employments[0].company == 'Java Solutions'


def test_cv_be_02(extract):
    result = extract('Experience\nBackend Developer Intern — Acme\n01/2024–06/2024\nUsed Python\nProjects\nProject: API demo\nBuilt using FastAPI')
    assert len(result.employments) == len(result.projects) == 1
    job, project = result.employments[0], result.projects[0]
    assert job.employment_type == 'INTERNSHIP'
    assert (job.start_date.month, job.end_date.month) == (1, 6)
    assert [mentions(result)[i].surface for i in job.skill_mention_ids] == ['Python']
    assert [mentions(result)[i].assertion for i in project.skill_mention_ids] == ['USED']
    assert [mentions(result)[i].surface for i in project.skill_mention_ids] == ['FastAPI']


def test_cv_be_01(extract):
    result = extract('Experience\nBackend Developer — A\n01/2020–12/2021\nUsed Python\nBackend Developer — B\n07/2022–12/2024\nUsed Java')
    assert len(result.employments) == 2
    a, b = result.employments
    assert (a.company, b.company) == ('A', 'B')
    assert (a.end_date.raw, b.start_date.raw) == ('12/2021', '07/2022')
    assert [mentions(result)[i].surface for i in a.skill_mention_ids] == ['Python']
    assert [mentions(result)[i].surface for i in b.skill_mention_ids] == ['Java']


def test_cv_ba_02(extract):
    result = extract('Experience\nBA — A\n2020–2021\nIndustry: B2B SaaS\nUsed SQL\nAccounting — B\n2021–2023\nIndustry: Banking')
    a, b = result.employments
    by_id = mentions(result)
    assert by_id[a.role_mention_id].canonical_name == 'Business Analyst'
    assert by_id[a.industry_mention_id].surface == 'B2B SaaS'
    assert by_id[b.role_mention_id].surface == 'Accounting'
    assert by_id[b.industry_mention_id].surface == 'Banking'
    assert a.industry_mention_id != b.industry_mention_id


def test_cv_da_02(extract):
    result = extract('Experience\nData Analyst — A\n2021–2023\nLearning Python')
    assert result.employments[0].start_date.precision == 'YEAR'
    assert result.employments[0].start_date.month is None
    assert next(m for m in result.mentions if m.surface == 'Python').assertion == 'LEARNING'


def test_cv_fs_01(extract):
    result = extract('Experience\nFrontend Developer — A\n01/2022–12/2023\nUsed React\nBackend Developer — B\n01/2022–12/2023\nUsed Python')
    a, b = result.employments
    assert a.start_date == b.start_date and a.end_date == b.end_date
    assert a.role_mention_id != b.role_mention_id
    assert a.id != b.id


def test_cv_fs_02(extract):
    result = extract('Experience\nFrontend Developer — A\n01/2022–12/2023\nUsed React\nBackend Developer — B\n07/2023–06/2024\nUsed Python\nBackend Developer Freelance — C\nUsed FastAPI')
    assert len(result.employments) == 3
    a, b, c = result.employments
    assert (a.end_date.raw, b.start_date.raw) == ('12/2023', '07/2023')
    assert c.employment_type == 'FREELANCE'
    assert c.start_date is c.end_date is None


def test_cv_qa_02(extract):
    result = extract('Experience\nQA Engineer — A\n01/2022–12/2023\nCertifications\nPreparing for ISTQB')
    assert result.certifications[0].status == 'PREPARING'
    assert (result.employments[0].start_date.raw, result.employments[0].end_date.raw) == ('01/2022', '12/2023')


def test_cv_qa_01(extract):
    result = extract('Experience\nQA Engineer — A\n01/2021–06/2024\nCertifications\nObtained ISTQB')
    assert result.certifications[0].status == 'OBTAINED'
    assert result.employments[0].end_date.raw == '06/2024'

def test_wrapped_usage_keeps_assertion_but_new_bullet_resets_it(extract):
    result = extract("Experience\nBackend Developer\n01/2022 - 01/2024\nSử dụng các công nghệ\nbao gồm React và Python\n- Đang học Angular")
    skills = {m.surface:m.assertion.value for m in result.mentions if m.entity_type == 'TECHNICAL_SKILL'}
    assert skills['React'] == skills['Python'] == 'USED'
    assert skills['Angular'] == 'LEARNING'

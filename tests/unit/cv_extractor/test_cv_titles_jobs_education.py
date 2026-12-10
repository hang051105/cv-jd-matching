"""Regression cases from the 13/11/2026 system audit (E2–E4, E6–E8)."""
import pytest

from app.services.cv_extractor.structural import school_span_end, split_seniority


def _roles(result):
    mentions = {m.id: m for m in result.mentions}
    return [(e.position_raw, mentions[e.role_mention_id].canonical_name if e.role_mention_id else None)
            for e in result.employments]


@pytest.mark.parametrize('title,base,grade', [
    ('Senior Frontend Developer', 'Frontend Developer', 'Senior'),
    ('Frontend Developer (Junior)', 'Frontend Developer', 'Junior'),
    ('AI Engineer (Fresher)', 'AI Engineer', 'Fresher'),
    ('Sr. Backend Engineer', 'Backend Engineer', 'Sr.'),
    # Role-changing words are not seniority grades.
    ('Team Lead', 'Team Lead', None),
    ('Lead Developer', 'Lead Developer', None),
    ('Data Analyst Intern', 'Data Analyst Intern', None),
])
def test_split_seniority_only_strips_pure_grades(title, base, grade):
    assert split_seniority(title) == (base, grade)


def test_seniority_prefixed_title_resolves_base_role_and_keeps_grade(extract):
    result = extract('Work Experience\nSenior Frontend Developer\nCông ty ABC | 02/2022 – 01/2024\n'
                     '• Built React apps.\nJunior Data Analyst\nCông ty XYZ | 01/2020 – 01/2022\n• Wrote SQL.')
    assert _roles(result) == [('Senior Frontend Developer', 'Frontend Developer'), ('Junior Data Analyst', 'Data Analyst')]
    role = next(m for m in result.mentions if m.id == result.employments[0].role_mention_id)
    assert role.evidence.text == 'Senior Frontend Developer'
    assert role.detection_metadata == {'seniority': 'Senior', 'base_title': 'Frontend Developer'}


def test_parenthesised_grade_is_still_a_title(extract):
    result = extract('Work Experience\nFrontend Developer (Junior)\nCông ty ABC | Tháng 6/2025 – Hiện tại\n• Built Vue apps.')
    assert _roles(result) == [('Frontend Developer (Junior)', 'Frontend Developer')]


def test_unknown_full_title_is_not_resolved_by_dropping_specialty(extract):
    # 'Senior' is stripped only when the remaining base title is itself a known role.
    result = extract('Work Experience\nSenior Cloud Engineer\nCông ty ABC | 02/2022 – 01/2024\n• Did things.')
    assert _roles(result) == [('Senior Cloud Engineer', None)]


# The synthetic document puts six lines on each page; keep each case on one page.
@pytest.mark.parametrize('bullet,tail', [
    ('• Kiểm tra hiển thị trên Chrome,', 'Firefox, Safari và Edge.'),
    ('• Áp dụng bảo mật: lưu khóa trong', 'Keychain/Keystore, chống chụp màn hình.'),
    # A lower-case tail opening with a Vietnamese title word is still a tail.
    ('• Viết tài liệu đặc tả yêu cầu (SRS) cho 6', 'lập trình viên trong sprint.'),
])
def test_wrapped_bullet_tail_is_not_a_new_job(extract, bullet, tail):
    result = extract(f'Work Experience\nFrontend Developer\nCông ty ABC | 06/2025 – Hiện tại\n{bullet}\n{tail}\n'
                     '• Gọi API REST bằng axios.')
    assert len(result.employments) == 1


def test_lowercase_title_after_tech_stack_starts_a_new_job(extract):
    result = extract('Work Experience\nFrontend Developer\nCông ty ABC | 06/2023 – 05/2025\n'
                     'Tech stack: React,\nRedux, Git\niOS Developer\nCông ty XYZ | 06/2021 – 05/2023')
    assert [e.position_raw for e in result.employments] == ['Frontend Developer', 'iOS Developer']


def test_new_job_after_unfinished_bullet_still_separates(extract):
    result = extract('Work Experience\nFrontend Developer\nCông ty ABC | 06/2023 – 05/2025\n'
                     '• Built React apps\nBackend Developer\nCông ty XYZ | 06/2021 – 05/2023\n• Wrote APIs.')
    assert _roles(result) == [('Frontend Developer', 'Frontend Developer'), ('Backend Developer', 'Backend Developer')]


@pytest.mark.parametrize('text,school', [
    ('Đại học Công nghệ Hà Thành – Cử nhân Công nghệ thông tin | 2020 – 2025', 'Đại học Công nghệ Hà Thành'),
    ('Đại học Bách Khoa | 2015 - 2019', 'Đại học Bách Khoa'),
    # A hyphen inside a school name is not a degree separator.
    ('Đại học Quốc gia Hà Nội - Trường Đại học Công nghệ', 'Đại học Quốc gia Hà Nội - Trường Đại học Công nghệ'),
])
def test_school_span_stops_at_degree_or_date(text, school):
    assert text[:school_span_end(text)].strip() == school


def test_combined_education_row_keeps_degree_and_major(extract):
    result = extract('Education\nĐại học Công nghệ Hà Thành – Cử nhân Công nghệ thông tin | 2020 – 2025')
    fact = result.educations[0]
    mentions = {m.id: m for m in result.mentions}
    assert fact.school == 'Đại học Công nghệ Hà Thành'
    assert mentions[fact.degree_mention_id].canonical_name == 'Đại học'
    assert mentions[fact.major_mention_id].canonical_name == 'Công nghệ thông tin'


def test_wrapped_school_name_is_joined(extract):
    result = extract('Education\nĐại học Công nghệ Hà\nThành – Cử nhân Công nghệ thông tin | 2022 – 2026')
    assert result.educations[0].school == 'Đại học Công nghệ Hà Thành'


def test_wrapped_language_entry_is_one_language(extract):
    result = extract('Languages\n• Tiếng Anh: đọc hiểu tài\nliệu kỹ thuật tốt, giao tiếp\ncơ bản')
    assert len(result.languages) == 1


def test_expected_graduation_is_studying_not_obtained(extract):
    result = extract('Education\nĐại học Tài chính – Cử nhân Công nghệ thông tin | 2022 – 2026 (dự kiến tốt nghiệp)')
    assert result.educations[0].assertion == 'STUDYING'


def test_major_wrapped_across_lines_is_read_whole(extract):
    result = extract('Education\nĐại học Tài chính – Cử nhân Công\nnghệ thông tin | 2022 – 2026 (dự\nkiến tốt nghiệp)')
    fact = result.educations[0]
    major = next(m for m in result.mentions if m.id == fact.major_mention_id)
    assert major.canonical_name == 'Công nghệ thông tin'
    assert fact.assertion == 'STUDYING'


@pytest.mark.parametrize('text,section', [('NGON NGU', 'LANGUAGES'), ('KINH NGHIEM LAM VIEC', 'WORK_EXPERIENCE'),
                                          ('HOC VAN', 'EDUCATION')])
def test_unaccented_headings_are_recognized(text, section):
    from app.services.cv_extractor.structure import heading
    assert heading(text) == section


def test_unaccented_intern_title_is_internship(extract):
    result = extract('Work Experience\nThuc tap sinh Data Engineer\nCông ty ABC | T6/2025 - T9/2025\n• Viết script Python.')
    assert result.employments[0].employment_type == 'INTERNSHIP'


def test_company_field_excludes_the_date_range(extract):
    result = extract('Work Experience\nFrontend Developer\nCông ty TNHH Phần mềm Hưng Phát | Tháng 8/2025 – Hiện tại\n• Built Vue apps.')
    fact = result.employments[0]
    assert fact.company == 'Công ty TNHH Phần mềm Hưng Phát'
    assert fact.start_date.raw == 'Tháng 8/2025'


@pytest.mark.parametrize('line,title', [
    ('Cloud Security Architect, 2017 - 2019', 'Cloud Security Architect'),
    ('- Worked as Django UI Developer from 2014 to 2017 at Acme', 'Django UI Developer'),
    ('Developed REST APIs for clients 2014 - 2017', None),
    ('Managed a team of five engineers 2018 - 2020', None),
])
def test_bullet_title(line, title):
    from app.services.cv_extractor.structural import bullet_title
    assert bullet_title(line) == title


@pytest.mark.parametrize('line,title', [
    ('- Motorboat operators (2014 - 2015)', 'Motorboat operators'),
    ('1. Desktop Automation Engineer (Company Name - 2017 - 2020)', 'Desktop Automation Engineer'),
    ('2017 - 2020: Actuary, Continental Insurance', 'Actuary'),
    ('1. Experience as a Recreation Worker from 2022 to 2023', 'Recreation Worker'),
    ('- Started his early career as a Physical Scientist (2008 - 2009) examining samples.', 'Physical Scientist'),
    ('- Operated as an Optometrist from 2001 - 2003', 'Optometrist'),
    ('IT Risk & Control Professional, XYZ Corp., 2010 - 2014', 'IT Risk & Control Professional'),
    ('Reputable ICT Corporation, 2013 - 2018.', None),
    ('- Operated various processes as and Tenders (2008-2012)', None),
    ('Developed REST APIs for clients, 2014 - 2017', None),
])
def test_structural_bullet_title(line, title):
    """16/11/2026: a short capitalised phrase alone before a dated bracket is the held title."""
    from app.services.cv_extractor.structural import bullet_title
    assert bullet_title(line) == title


@pytest.mark.parametrize('raw,clean', [
    ('2. Oracle Business Systems Analyst ()', 'Oracle Business Systems Analyst'),
    ('In my previous job as Aerospace Engineer', 'Aerospace Engineer'),
    ('2 years as a Senior Web Developer', 'Senior Web Developer'),
    ('Frontend Developer (Junior)', 'Frontend Developer (Junior)'),
    ('Senior Java Developer/Architect', 'Senior Java Developer/Architect'),
])
def test_clean_title(raw, clean):
    from app.services.cv_extractor.structural import clean_title
    assert clean_title(raw) == clean


@pytest.mark.parametrize('line,title', [
    ('- Worked from 2016 to 2020 as Textile - apparel - and furnishings workers.', 'Textile - apparel - and furnishings workers'),
    ('- Served a year (2015 - 2016) as a Computer and information systems manager.', 'Computer and information systems manager'),
    ('- Position of Wind turbine service technicians maintained from (2010 - 2015).', 'Wind turbine service technicians'),
    ('- Took role of Industrial Engineers from (2009 - 2010) improving processes.', 'Industrial Engineers'),
    ('- Delved in the professional realm as a Physical Scientists operating from 2008 - 2009.', 'Physical Scientists'),
    ('In 2019 - 2020 as part of the team I led', None),
])
def test_title_around_date_range(line, title):
    from app.services.cv_extractor.structural import bullet_title
    assert bullet_title(line) == title


def test_header_title_keeps_its_bracket(extract):
    """17/11/2026 CV100 regression guard: CV022 '(bán thời gian)' stays in the title."""
    result = extract('Kinh nghiệm làm việc\nThực tập sinh Web (bán thời gian)\nCông ty ABC | 01/2025 – 06/2025\n• Làm web.')
    assert [e.position_raw for e in result.employments] == ['Thực tập sinh Web (bán thời gian)']


def test_engineer_degree_is_university_level_only_in_education():
    """17/11/2026 taxonomy 4.2.13: 'Kỹ sư' degree is Đại học; 'Kỹ sư dữ liệu' in a summary is a job."""
    import asyncio
    from pathlib import Path
    from app.domain.document import ParsedDocument
    from app.services.cv_extractor import CVExtractor
    from scripts.benchmark_extraction import taxonomy_from
    taxonomy = asyncio.run(taxonomy_from(Path(__file__).resolve().parents[3] / 'data/taxonomy_runtime/taxonomy_v4.2.13.json'))
    text = ('GIỚI THIỆU\nKỹ sư dữ liệu với hơn 4 năm kinh nghiệm xây dựng pipeline.\n\n'
            'HỌC VẤN\nĐại học Công nghệ Hà Thành – Kỹ sư Công nghệ thông tin | 2018 – 2022\n')
    cv = CVExtractor(taxonomy).extract(ParsedDocument(canonical_text=text, parsing_method='TEXT'), document_id='cv')
    mentions = {m.id: m for m in cv.mentions}
    degrees = [m for m in cv.mentions if m.entity_type == 'DEGREE']
    assert [m.canonical_name for m in degrees] == ['Đại học']
    assert [mentions[e.degree_mention_id].canonical_name for e in cv.educations] == ['Đại học']


def test_data_analysis_is_a_skill_outside_education_and_a_major_inside():
    """17/11/2026 taxonomy 4.2.14: 'Phân tích dữ liệu' is the Data Analytics skill unless studied."""
    import asyncio
    from pathlib import Path
    from app.domain.document import ParsedDocument
    from app.services.cv_extractor import CVExtractor
    from scripts.benchmark_extraction import taxonomy_from
    taxonomy = asyncio.run(taxonomy_from(Path(__file__).resolve().parents[3] / 'data/taxonomy_runtime/taxonomy_v4.2.14.json'))
    text = ('GIỚI THIỆU\nData Analyst với 6 năm kinh nghiệm phân tích dữ liệu khách hàng.\n\n'
            'HỌC VẤN\nĐại học Kinh tế – Cử nhân chuyên ngành Phân tích dữ liệu | 2014 – 2018\n')
    cv = CVExtractor(taxonomy).extract(ParsedDocument(canonical_text=text, parsing_method='TEXT'), document_id='cv')
    found = sorted((m.entity_type, m.canonical_name) for m in cv.mentions if m.surface.lower() == 'phân tích dữ liệu')
    assert found == [('MAJOR', 'Phân tích dữ liệu'), ('TECHNICAL_SKILL', 'Data Analytics')]


def test_wrapped_degree_cue_in_narrow_column():
    """18/11/2026 CV068 (two-column PDF): 'Ngân\nhàng Sông Hồng – Cử\nnhân …' keeps school, degree and majors."""
    import asyncio
    from pathlib import Path
    from app.services.cv_extractor import CVExtractor
    from app.services.document_parser.service import DocumentParserService
    from scripts.benchmark_extraction import taxonomy_from
    root = Path(__file__).resolve().parents[3]
    pdf = root / 'tests/fixtures/cv_pdfs/CV068_JD068.pdf'  # copy of benchmark CV068
    doc = DocumentParserService().parse_file(pdf.read_bytes(), document_type='CV',
                                             original_filename=pdf.name).document
    taxonomy = asyncio.run(taxonomy_from(root / 'data/taxonomy_runtime/taxonomy_v4.2.14.json'))
    result = CVExtractor(taxonomy).extract(doc, document_id='cv')
    mentions = {m.id: m for m in result.mentions}
    education, = result.educations
    assert education.school == 'Học viện Tài chính Ngân hàng Sông Hồng'
    assert mentions[education.degree_mention_id].canonical_name == 'Đại học'
    assert {m.canonical_name for m in result.mentions if m.entity_type == 'MAJOR' and m.evidence.section == 'EDUCATION'} >= {'Tài chính'}

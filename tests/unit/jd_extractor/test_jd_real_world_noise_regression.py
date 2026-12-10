"""Regression cases from recruiter verification of a real Business Analyst JD."""


def test_contextual_taxonomy_terms_do_not_leak_from_responsibilities_or_benefits(extract):
    result = extract('''Mô tả công việc
Xây dựng các mô hình nghiệp vụ, quy trình nghiệp vụ và tài liệu phân tích cần thiết.
Xây dựng kế hoạch phát triển sản phẩm và theo dõi dữ liệu sử dụng.
Yêu cầu ứng viên
Tốt nghiệp Đại học chuyên ngành Công nghệ thông tin, Hệ thống thông tin, Giáo dục, Kinh tế, Quản trị kinh doanh.
Có kinh nghiệm làm việc ở vị trí Business Analyst (BA) ít nhất 3 năm, ưu tiên domain Giáo dục.
Kiến thức ngành
IT - Phần mềm, Thương mại điện tử
Kỹ năng cần có
Figma
Kỹ năng nên có
SQL
Quyền lợi ứng viên
Được đóng đầy đủ bảo hiểm và tham gia du lịch hằng năm.
Địa điểm làm việc
Hà Nội: Phường Giảng Võ (quận Ba Đình cũ)
Thời gian làm việc
Thứ 2 - Thứ 6 (08:00 - 17:00)
''')

    majors = [m.surface.casefold() for m in result.mentions if m.entity_type == 'MAJOR']
    assert 'xây dựng' not in majors
    assert 'bảo hiểm' not in majors
    assert 'du lịch' not in majors
    assert {'công nghệ thông tin', 'hệ thống thông tin', 'giáo dục', 'kinh tế', 'quản trị kinh doanh'} <= set(majors)

    roles = [m.surface for m in result.mentions if m.entity_type == 'ROLE']
    assert 'Ba' not in roles
    assert any(m.canonical_name == 'Business Analyst' for m in result.mentions if m.entity_type == 'ROLE')

    industries = {m.canonical_name for m in result.mentions if m.entity_type == 'INDUSTRY' and m.canonical_name}
    assert {'Công nghệ thông tin', 'Phần mềm', 'Thương mại điện tử'} <= industries

    active_text = '\n'.join(c.evidence[0].text for c in result.requirement_clauses
                            if c.requiredness in ('REQUIRED', 'PREFERRED'))
    for noise in ('Quyền lợi ứng viên', 'bảo hiểm', 'du lịch', 'Địa điểm làm việc', 'Ba Đình',
                  'Thời gian làm việc', 'Thứ 2 - Thứ 6'):
        assert noise.casefold() not in active_text.casefold()

    # Headings establish context and never become clauses by themselves.
    clause_texts = {c.evidence[0].text.strip() for c in result.requirement_clauses}
    assert not {'Kiến thức ngành', 'Kỹ năng cần có', 'Kỹ năng nên có', 'Quyền lợi ứng viên',
                'Địa điểm làm việc', 'Thời gian làm việc'} & clause_texts


def test_short_role_alias_does_not_match_ba_dinh(extract):
    result = extract('Requirements\nĐịa điểm: quận Ba Đình, Hà Nội')
    assert not any(m.entity_type == 'ROLE' and m.canonical_name == 'Business Analyst' for m in result.mentions)


def test_single_major_needs_education_context(extract):
    responsibility = extract('Responsibilities\nXây dựng tài liệu và xây dựng kế hoạch sản phẩm')
    assert not any(m.entity_type == 'MAJOR' for m in responsibility.mentions)
    education = extract('Requirements\nTốt nghiệp Đại học chuyên ngành Xây dựng')
    assert any(m.entity_type == 'MAJOR' and m.canonical_name == 'Xây dựng' for m in education.mentions)


def test_industry_heading_disambiguates_cross_type_terms(extract):
    result = extract('Kiến thức ngành\nIT - Phần mềm, Thương mại điện tử')
    assert result.requirement_clauses
    assert all(c.requiredness == 'REQUIRED' for c in result.requirement_clauses)
    assert {'Công nghệ thông tin', 'Phần mềm', 'Thương mại điện tử'} <= {
        m.canonical_name for m in result.mentions if m.entity_type == 'INDUSTRY'
    }
    assert not any(m.entity_type == 'MAJOR' for m in result.mentions)


def test_benefits_location_and_schedule_are_informational_not_active_requirements(extract):
    result = extract('''Quyền lợi ứng viên
Mức lương cạnh tranh theo kinh nghiệm.
Được đóng bảo hiểm.
Địa điểm làm việc
Hà Nội: Ba Đình
Thời gian làm việc
Thứ 2 - Thứ 6
''')
    assert result.requirement_tree is None
    assert not any(c.requiredness in ('REQUIRED', 'PREFERRED') for c in result.requirement_clauses)


def test_preferred_subcondition_does_not_downgrade_required_experience_clause(extract):
    result = extract('Requirements\nCó ít nhất 3 năm kinh nghiệm BA, ưu tiên ít nhất 1 năm domain Giáo dục')
    assert [clause.requiredness.value for clause in result.requirement_clauses] == ['REQUIRED', 'PREFERRED']
    assert result.requirement_clauses[0].expression.type == 'ATOM'
    assert any(atom.experience_constraint and atom.experience_constraint.duration.value == 3
               for atom in result.requirement_atoms)
    assert any(atom.experience_constraint and atom.experience_constraint.duration.value == 1
               for atom in result.requirement_atoms)


def test_major_substring_does_not_leak_from_active_skill_word(extract):
    result = extract('Requirements\nSử dụng thành thạo các công cụ mô hình hóa như UML và BPMN')
    assert not any(m.entity_type == 'MAJOR' and m.surface.casefold() == 'hóa' for m in result.mentions)

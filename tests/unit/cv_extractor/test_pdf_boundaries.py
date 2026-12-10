def test_pdf_gaps_keep_skills_with_dated_employment(extract):
    result = extract("Kinh nghiệm\nFull Stack Developer\n08/2022 - Nay\n\nCompany: Example Technologies\n\nSử dụng React và Node.js\n\nBackend Developer Intern\n01/2022 - 07/2022\n\nUsed Python\nGiải thưởng\nNhân viên xuất sắc")
    assert len(result.employments) == 2
    first, second = result.employments
    assert first.start_date.raw == "08/2022"
    assert first.end_date.is_present
    assert second.start_date.raw == "01/2022"
    by_id = {m.id: m for m in result.mentions}
    assert {by_id[i].surface for i in first.skill_mention_ids} == {"React", "Node.js"}
    assert {by_id[i].surface for i in second.skill_mention_ids} == {"Python"}


def test_intern_and_reference_are_not_additional_professional_jobs(extract):
    result = extract('Kinh nghiệm\nFull Stack Developer\n01/2022 - 01/2024\nExample Technologies\nUsed Python\nIntern Web Developer\n01/2021 - 06/2021\nExample Studio\nUsed Java\n⭐\nHoạt động\nProject: Portfolio\nUsed React\nNgười giới thiệu\nSenior Developer\nCompany: Elsewhere')
    assert len(result.employments) == 2
    assert result.employments[0].company == 'Example Technologies'
    assert result.employments[1].employment_type == 'INTERNSHIP'
    assert all(e.text != '⭐' for f in result.employments for e in f.evidence)


def test_pdf_education_stays_with_school_and_graduation_evidence(extract):
    result = extract('Học vấn\nCử nhân Công nghệ thông tin\n2017 - 2021\n\nTrường Đại học Example\n\nChuyên ngành: Công nghệ thông tin\n\nĐồ án tốt nghiệp: Quản lý kho')
    assert len(result.educations) == 1
    assert result.educations[0].school == 'Trường Đại học Example'
    assert result.educations[0].assertion == 'OBTAINED'
    assert result.educations[0].degree_mention_id

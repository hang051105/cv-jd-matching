def test_industry_initials_follow_local_context_not_later_word_nganh(extract):
    text = ('Yêu cầu\nTừ 3 - 8 năm kinh nghiệm trong lĩnh vực CNTT cho ngành Tài chính, '
            'phát triển dự án trong lĩnh vực CNTT.\nTốt nghiệp Đại học ngành CNTT.')
    result = extract(text)
    terms = [m for m in result.mentions if m.surface == 'CNTT']
    assert len([m for m in terms if m.entity_type == 'INDUSTRY']) == 2
    assert len([m for m in terms if m.entity_type == 'MAJOR']) == 1
    assert all(m.canonical_name == 'Công nghệ thông tin' for m in terms)
    assert all(text[m.evidence.start:m.evidence.end] == 'CNTT' for m in terms)

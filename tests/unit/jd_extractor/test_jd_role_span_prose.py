"""19/11/2026 JD042/JD034/JD023: prose, courses and products are not titles or skills."""
from app.services.role_spans import role_spans
from app.services.skill_candidate_policy import skill_context_is_safe


def spans(text):
    return [text[a:b] for a, b in role_spans(text)]


def test_course_subject_is_not_a_role():
    assert spans('Đã được đào tạo các khóa Tester cơ bản') == []
    assert spans('Hoàn thành lớp Tester') == []


def test_vietnamese_prose_is_not_absorbed_into_a_title():
    assert spans('Có kinh nghiệm trong lĩnh vực Data Analyst') == ['Data Analyst']
    assert spans('được xem xét đánh giá ở cấp độ Technical Leader') == ['Technical Leader']
    assert spans('Thực Tập Sinh Tester') == ['Thực Tập Sinh Tester']
    assert spans('Senior Java Developer') == ['Senior Java Developer']


def test_named_product_is_not_a_role():
    assert spans('sử dụng tài khoản Apple Developer Center, App Store Connect') == []
    assert spans('Apple Developer Program') == []


def test_passive_received_training_is_not_a_skill():
    for text in ('Đã được đào tạo các khóa Tester', 'bạn sẽ được đào tạo qua các dự án'):
        a = text.index('đào tạo')
        assert not skill_context_is_safe(text, a, a + 7, 'SOFT_SKILL')
    text = 'Chịu được áp lực công việc'
    a = text.index('áp lực')
    assert skill_context_is_safe(text, a, a + 6, 'SOFT_SKILL')
    text = 'Có kỹ năng đào tạo nhân viên mới'
    a = text.index('đào tạo')
    assert skill_context_is_safe(text, a, a + 7, 'SOFT_SKILL')

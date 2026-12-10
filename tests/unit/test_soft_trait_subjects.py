import pytest
from app.services.extraction_context_policy import context_error


@pytest.mark.parametrize('text,surface',[
    ('The system has Learning Agility.','Learning Agility'),
    ('Mô hình có khả năng học hỏi nhanh.','học hỏi nhanh'),
])
def test_nonhuman_subject_is_not_applicant_soft_trait(text,surface):
    start=text.index(surface)
    assert context_error(text,start,start+len(surface),'SOFT_SKILL','Learning Agility')=='NONHUMAN_SUBJECT_NOT_APPLICANT_SOFT_TRAIT'


@pytest.mark.parametrize('text,surface',[
    ('The applicant has Learning Agility.','Learning Agility'),
    ('A software engineer has Learning Agility.','Learning Agility'),
    ('Ứng viên có kinh nghiệm xây dựng hệ thống và học hỏi nhanh.','học hỏi nhanh'),
])
def test_human_subject_is_not_rejected_by_system_word_elsewhere(text,surface):
    start=text.index(surface)
    assert context_error(text,start,start+len(surface),'SOFT_SKILL','Learning Agility') is None

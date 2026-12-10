"""Frozen README wording; placeholders come only from structured snapshots."""
from decimal import Decimal

EXACT_USED_EMPLOYMENT = 'Ứng viên có minh chứng sử dụng {concept} trong kinh nghiệm làm việc.'
LEARNING = 'Ứng viên đề cập {concept} ở trạng thái đang học.'
SAME_GROUP = ('Không tìm thấy minh chứng trực tiếp về {required}. '
    'Ứng viên có kinh nghiệm {candidate} xác định thuộc cùng nhóm {group}.')
SEMANTIC_PARTIAL = 'Hệ thống tìm thấy minh chứng có mức tương đồng ngữ nghĩa với yêu cầu.'
EXPERIENCE = 'Ứng viên có {components}. Yêu cầu JD: tối thiểu {required} năm.'
CROSS_EMPLOYMENT = ('Ứng viên có kinh nghiệm {role} và có kinh nghiệm trong ngành {industry}, '
    'nhưng hai minh chứng thuộc hai vị trí làm việc khác nhau.')
LANGUAGE_CONVERSION = ('Theo bảng quy đổi ngoại ngữ của hệ thống: '
    '{source_test} {source_score} → CEFR {candidate_cefr}. '
    'Yêu cầu {required_test} {required_score} tương ứng CEFR {required_cefr}.')
# This negative claim requires an explicit upstream absence decision. Current
# Phase 8 has no such flag, so the service does not use this sentence.
LANGUAGE_SOURCE_ABSENCE = 'CV không cung cấp {required_test} nhưng có {source_test} {source_score}. '

QUESTIONS = {
    'STATED_NOT_USED': 'Bạn có thể mô tả một tình huống thực tế đã sử dụng {concept} và phần việc bạn trực tiếp thực hiện không?',
    'LEARNING': 'Bạn đang học {concept} qua hoạt động nào và đã thực hành những gì?',
    'PARTIAL_ROLE': 'Bạn có thể mô tả trách nhiệm thực tế liên quan đến vai trò {concept} trong công việc đã nêu không?',
    'UNCERTAIN_EVIDENCE': 'Bạn có thể làm rõ minh chứng liên quan đến yêu cầu {concept} không?',
}


def number(value, *, at_least_one_decimal=False):
    text = format(Decimal(str(value)), 'f')
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return text + '.0' if at_least_one_decimal and '.' not in text else text

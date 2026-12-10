"""Explicit local JD policies; no claim about a student's obtained CV degree."""
import re

STUDENT = r'(?:final[- ]year student|sinh viên năm cuối)'

def degree_student_alternative(text):
    return bool(re.search(r'(?i)\b(?:or|hoặc)\s+(?:(?:đang\s+)?(?:là\s+)?|a\s+)?'+STUDENT+r'\b',text))

def ignored_eligibility(text):
    value=re.sub(r'^\s*(?:\d+[.)/]\s*|[+•●▪⁃−*-]\s*)','',text).strip()
    if re.fullmatch(r'(?i)(?:(?:đang|hiện|là|currently|a|an)\s+)*(?:'+STUDENT+r'|sinh viên|student)[.!]?\s*',value):return True
    # Student/new-graduate preference alone is non-scoring under the approved
    # policy; never consume an attached skill, degree or experience clause.
    if re.fullmatch(r'(?i)(?:ưu tiên\s+)?(?:các\s+)?(?:bạn\s+)?sinh viên\s+mới\s+ra\s+trường[.!]?\s*',value):return True
    if re.fullmatch(r'(?i)(?:(?:cư trú|sinh sống|sống|có hộ khẩu|thường trú)\s+(?:tại|ở)|reside in|living in|based in|residen(?:ce|cy)\s*:)\s+[^.;\n]+[.!]?\s*',value):
        return not re.search(r'(?i)\b(?:kinh nghiệm|kỹ năng|thành thạo|biết|bằng lái|chứng chỉ)\b',value)
    if re.fullmatch(r'(?i)(?:male|female)(?:\s*(?:or|/)\s*(?:male|female))?[.!]?\s*',value):return True
    if re.fullmatch(r'(?i)age\s*(?:[:：]\s*)?(?:[<>]=?|under|over|at most|at least)?\s*\d+(?:\s*[-–]\s*\d+)?(?:\s*years? old)?[.!]?\s*',value):return True
    return False

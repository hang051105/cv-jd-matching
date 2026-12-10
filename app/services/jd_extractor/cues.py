"""Shared lexical boundaries; duration constraints are parsed separately."""
import re

LEAD_IN = re.compile(r'(?i)^\s*(?:(?:có|với|về|trong|am hiểu|hiểu biết|kinh nghiệm|kiến thức|kỹ năng|kĩ năng|nắm vững|experience|knowledge|proficiency|with|in|of)\b\s*)*')
ASCII_NAME = re.compile(r'[A-Za-z][A-Za-z0-9.+#_-]*(?:\s+[A-Za-z0-9.+#_-]+){0,2}')
ASCII_STOP = {'the', 'a', 'an', 'tools', 'tool', 'and', 'or', 'etc', 'strong', 'good', 'best', 'practices', 'experience', 'knowledge'}
UNKNOWN_CUE = re.compile(
    r'\b(?i:(?P<cue>knowledge of|experience (?:with|in)|(?:kinh nghiệm|kiến thức|hiểu biết)\s+(?:với|về|trong)|am hiểu|sử dụng|thành thạo|xây dựng))\s+'
    r'(?P<term>[\w.+#/-]+(?:\s+(?!(?i:and|or|và|hoặc|hay|để|nhằm|is|là|required|preferred|must|years?|months?|năm|tháng)\b)[^\W\d_][\w.+#/-]*){0,7})')
FALLBACK = re.compile(
    r'\b(?:(?:có\s+)?(?:hiểu biết|kiến thức|kinh nghiệm)\s+(?:về|với|trong)|am hiểu|hiểu biết|có khả năng|khả năng|có kiến thức về|biết|thành thạo|có tư duy|kỹ năng|kĩ năng|experience (?:with|in)|knowledge of)\s+(?P<term>.+?)[.\s]*$', re.I)
PREP = re.compile(r'^(?:(?:về|với|trong|lĩnh vực|of|with|in)\s+)+', re.I)

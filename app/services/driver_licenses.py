"""Contextual licence classes; bare class codes never become global aliases."""
import re

PREFIX = r'(?:bằng lái(?:\s+xe(?:\s+ô tô)?)?|giấy phép lái xe|driving licen[cs]e|driver[’\x27]?s? licen[cs]e)'
CLASS = r'[A-F][1-9]?'

def license_spans(text):
    for match in re.finditer(r'(?i)\b'+PREFIX+r'\s*(?:(?:hạng|class|category)\s*)?(?P<grade>'+CLASS+r')?(?!\w)',text):
        grade=match['grade']
        yield match.start(),match.end(),grade.upper() if grade else None
        if grade:
            end=match.end()
            while True:
                tail=re.match(r'(?i)\s*(?:,|/|hoặc|hay|or|và|and)\s*(?P<grade>'+CLASS+r')(?!\w)',text[end:])
                if not tail:break
                yield end+tail.start('grade'),end+tail.end('grade'),tail['grade'].upper()
                end+=tail.end()

def canonical_license(grade):
    return f'Bằng lái xe hạng {grade}' if grade else None

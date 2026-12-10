"""Extract source numeric constraints; no effective minimum or scoring conversion."""
import re

from app.domain.requirement import NumericComparator, NumericConstraint, MentionQualifier

from app.services.source_quantities import NUMBER, PREFIX, NUMERIC, WORDS, DURATION_NUMBER, DURATION
SCORE = re.compile(rf'\s*{NUMERIC}', re.I)


def duration_matches(text):
    """Explicit professional quantities only; an educational course has its own scope."""
    matches = []
    for match in DURATION.finditer(text):
        if re.match(r'\s+(?:degree|course|diploma|program(?:me)?|bằng|khóa học)\b', text[match.end():], re.I):
            continue
        # A chained age range (25-30 - 3 years experience) ends before
        # the professional quantity. Keep original-string offsets.
        before = text[max(0, match.start()-50):match.start()]
        if match['upper'] and re.search(r'\d+[ \t]*[-–—][ \t]*$', before):
            match = DURATION.match(text, match.start('upper'))
        matches.append(match)
    return matches



def number_value(value):
    return float(WORDS[value.casefold()]) if value.casefold() in WORDS else float(value.replace(',', '.'))


def numeric(match: re.Match, unit: str) -> NumericConstraint:
    value = number_value(match['value'])
    upper = match['upper']
    if upper:
        return NumericConstraint(comparator=NumericComparator.BETWEEN, value=value,
                                 upper_value=number_value(upper), unit=unit)
    prefix = match['prefix'].casefold().strip().rstrip(',').strip()
    comparator = NumericComparator.EQ
    if match.string[match.end():].startswith('+') or match.groupdict().get('plus'):
        comparator = NumericComparator.GTE
    if prefix in ('>=', '≥', 'từ', 'ít nhất', 'tối thiểu', 'at least', 'at minimum', 'minimum', 'minimum of'):
        comparator = NumericComparator.GTE
    elif prefix in ('>', 'trên', 'hơn', 'over', 'more than'):
        comparator = NumericComparator.GT
    elif prefix in ('<', 'dưới', 'under', 'less than'):
        comparator = NumericComparator.LT
    elif prefix in ('<=', '≤', 'tối đa', 'không quá', 'at most'):
        comparator = NumericComparator.LTE
    if not prefix and not upper and re.match(r'(?i)\s*(?:trở lên|hoặc hơn|or more|and above)\b',match.string[match.end():]):
        comparator = NumericComparator.GTE
    if not prefix and not upper and re.match(r'(?i)\s*trở xuống\b',match.string[match.end():]):
        comparator = NumericComparator.LTE
    suffix=match.groupdict().get('bound_suffix')
    if suffix:
        bound=NumericComparator.LTE if suffix.casefold() in ('or less','or fewer') else NumericComparator.GTE
        if prefix and comparator not in (bound,NumericComparator.EQ):
            raise ValueError('Contradictory duration comparator in source')
        comparator=bound
    return NumericConstraint(comparator=comparator, value=value, unit=unit)


def numeric_duration(match: re.Match, unit: str) -> NumericConstraint:
    result = numeric(match, unit)
    if result.comparator == NumericComparator.EQ and not match['prefix'].strip():
        return result.model_copy(update={'comparator': NumericComparator.GTE, 'comparator_inferred': True})
    return result


def generic_industry_tenure(text, durations):
    if len(durations) != 1:
        return False
    amount = durations[0]
    return bool(re.fullmatch(r'(?i)\s*(?:armed with\s+)?', text[:amount.start()])
                and re.fullmatch(r'(?i)\s*(?:of\s+)?industry experience\s*[.]?\s*', text[amount.end():]))


def generic_experience_scope(text, durations, excluded=(), independent=()):
    """Only grammatical work-experience prose supports an unscoped total.

    A named but unrecognized object must remain reviewable, rather than become
    credit for any career. Mask user-excluded metadata without rewriting source.
    """
    if generic_industry_tenure(text, durations):
        return True  # The source states professional tenure without naming an industry.
    remaining=list(text)
    for a,b in [*(m.span() for m in durations),*excluded]:remaining[a:b]=[' ']*(b-a)
    # Review the employment phrase, not unrelated prose earlier in the clause.
    # Named objects between the quantity and experience cue remain visible.
    if len(durations)==1:
        duration=durations[0]
        cues=list(re.finditer(r'(?i)\b(?:kinh nghiệm|experience|kn)\b',text))
        for cue in sorted(cues,key=lambda c:min(abs(c.end()-duration.start()),abs(c.start()-duration.end()))):
            a,b=(cue.end(),duration.start()) if cue.end()<=duration.start() else (duration.end(),cue.start())
            if a>b:continue
            bridge=text[a:b]
            bridge=re.sub(r'(?i)\b(?:of|work|working|professional|commercial|làm việc|ít nhất|tối thiểu|từ|trên|hơn|at least|minimum|over|more than)\b',' ',bridge)
            if re.search(r'\w',bridge):continue
            start=cue.start() if cue.end()<=duration.start() else 0
            if cue.end()<=duration.start():
                prefix=re.search(r'(\w+)\s+$',text[:cue.start()])
                grammatical_lead=bool(re.search(r'(?i)\b(?:yêu cầu|ưu tiên|ít nhất|tối thiểu)\s*$',text[:cue.start()]))
                if prefix and not grammatical_lead and prefix[1].casefold() not in {'có','cần','phải','đã','nam','nữ','prior','previous','professional','commercial','work','working','total','overall','proven','of'}:
                    start=prefix.start()
            remaining[:start]=[' ']*start
            break
    if durations:
        first=min(m.start() for m in durations);last=max(m.end() for m in durations)
        for a,b in independent:
            if b<=first:
                joins=list(re.finditer(r'(?i)[,;]|\.(?=\s|$)|\s[-–—]\s|\b(?:and|và)\b',text[b:first]))
                if joins:
                    stop=b+joins[-1].end();remaining[:stop]=[' ']*stop
                elif not re.search(r'\w',re.sub(r'(?i)\b(?:với công việc|trong công việc|kinh nghiệm|experience|làm việc|đọc hiểu|giao tiếp|yêu cầu|tốt|trở lên|từ|có|ít nhất|tối thiểu)\b',' ',text[b:first])):
                    remaining[:first]=[' ']*first
            elif a>=last:
                joins=list(re.finditer(r'(?i)[,;]|\.(?=\s|$)|\s[-–—]\s|\b(?:and|và)\b',text[last:a]))
                if joins:
                    start=last+joins[0].start();remaining[start:]=[' ']*(len(text)-start)
        # A new requirement/status cue ends the local experience object. Keep
        # all atoms and raw source; only this scope-review check is localized.
        sibling=re.search(r'(?i)\b(?:Có (?:thể|khả năng|kỹ năng|kiến thức)|Tốt nghiệp|Năng động|Chăm chỉ|Trung thực|Chủ động|Cẩn thận|Nhanh nhẹn|Siêng năng|Chịu khó|Ham học hỏi|Tinh thần|Sức khỏe|Chấp nhận sinh viên|Độ tuổi|Địa điểm làm việc|Thời gian làm việc(?=\s*:)|Kỹ năng|Khả năng|Giao tiếp|Tận tâm|Tiếng (?:Anh|Trung|Nhật|Hàn))\b',text[last:])
        if sibling:
            start=last+sibling.start();remaining[start:]=[' ']*(len(text)-start)
        level=re.search(r'(?i)\bCấp bậc\s*:\s*Nhân viên\b',text[last:])
        if level:
            a=last+level.start();b=last+level.end();remaining[a:b]=[' ']*(b-a)
    value=''.join(remaining)
    value=re.sub(r'(?i)\s+[-–—]\s+Chi tiết trao đổi khi phỏng vấn[.!\s]*$',' ',value)
    value=re.sub(r'(?i)\b(?:kinh nghiệm|kn|làm việc|trở lên|trở xuống|hoặc hơn|ít nhất|tối thiểu|yêu cầu|cần thiết|là lợi thế|ứng viên|ưu tiên|or more|and above|at least|work experience|working experience)\b',' ',value)
    value=re.sub(r'(?i)\b(?:có|cần|phải|đã|từ|và|hoặc|experience|work|working|professional|commercial|overall|total|prior|previous|required|preferred|necessary|mandatory|optional|is|are|a|an|the|of|for|have|having|must|should|candidates?|minimum|and|or)\b',' ',value)
    return not re.search(r'\w',value)


def qualifier(text: str, local_start: int, kind: str, local_end: int | None = None, canonical: str | None = None) -> MentionQualifier:
    from app.services.software_classes import TOOL_CLASSES
    if kind=='TECHNICAL_SKILL' and canonical in TOOL_CLASSES:return MentionQualifier.GENERIC_CAPABILITY
    if kind == 'CAPABILITY':
        from app.services.source_criteria import whole_predicate
        if canonical is None and whole_predicate(text[local_start:local_end]) is not None:return MentionQualifier.NORMAL
        return MentionQualifier.GENERIC_CAPABILITY
    # Only an explicit one-member technology-group requirement is generic.
    # A named technology in the same clause keeps its own NORMAL qualifier.
    if kind == 'TECHNICAL_SKILL' and canonical in {'Backend Development', 'Frontend Development', 'Programming'}:
        before, after = text[:local_start], text[local_end or local_start:]
        english = re.search(r'\b(?:at least\s+)?(?:one|any|a)\s+(?:(?:technology|framework|language)\s+(?:in\s+(?:the\s+)?)?)?$', before, re.I)
        vietnamese = re.search(r'\b(?:(?:ít nhất|tối thiểu)\s+)?(?:một|1)\s+(?:công nghệ|framework|ngôn ngữ)\s+(?:thuộc\s+(?:nhóm\s+)?)?$', before, re.I)
        suffix = re.match(r'\s+(?:technology|technologies|framework|language)\b', after, re.I)
        if vietnamese or (english and (suffix or re.search(r'\b(?:technology|framework|language)\s+(?:in\s+(?:the\s+)?)?$', before, re.I))):
            return MentionQualifier.GENERIC_CAPABILITY
    if kind == 'DEGREE' and re.search(r'\b(?:chuyên ngành|ngành|major)\b', text[local_end or local_start:], re.I):
        return MentionQualifier.NORMAL
    # A modifier belongs to the adjacent term, not every term in the sentence.
    # "phân vùng tương đương" names a technique rather than an open choice.
    suffix = text[local_end if local_end is not None else local_start:]
    if kind=='MAJOR' and re.match(r'(?i)\s*,?\s*(?:hoặc|hay|or)\s+(?:(?:các|những)\s+)?(?:(?:chuyên\s+)?ngành\s+)?liên quan(?:\s+khác)?\b|\s*,?\s*or\s+(?:an?\s+)?(?:other\s+)?related\s+(?:fields?|majors?|disciplines?)\b',suffix):
        return MentionQualifier.RELATED_ALLOWED
    from .relations import EQUIVALENCE_TAIL
    parenthetical = re.sub(r'^\s*\(\s*', '', suffix) if re.match(r'\s*\(', suffix) else ''
    if EQUIVALENCE_TAIL.match(suffix) or parenthetical and EQUIVALENCE_TAIL.match(parenthetical):
        return MentionQualifier.EQUIVALENT_ALLOWED
    if re.match(r'\s*(?:(?:hoặc|và|or|and)\s+)?(?:(?:công nghệ|ngành|lĩnh vực|technology|field)\s+)?(?:liên quan|related)\b', suffix, re.I) and kind != 'DEGREE':
        return MentionQualifier.RELATED_ALLOWED
    return MentionQualifier.NORMAL

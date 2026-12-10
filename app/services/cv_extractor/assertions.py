"""Local assertion cues are independent of taxonomy normalization confidence."""
import re

from app.domain.common import CandidateAssertion as A
from app.domain.candidate import EmploymentType

LIMITED = r'\b(?:chưa thành thạo|không thành thạo|limited (?:knowledge|experience|proficiency)(?: of| in| with)?)\b'
NEGATION = r'\b(?:không (?:có (?:kinh nghiệm|kiến thức)(?: về)?|sử dụng|biết|rành)|chưa (?:từng (?:dùng|sử dụng)|có kinh nghiệm|sử dụng|biết)|(?:no knowledge of|without experience(?: in| with)?|no experience(?: with)?)|not experienced(?: in| with)?|not (?:used|implemented|configured|deployed|maintained|administered|operated|oversaw)|never (?:used|implemented|configured|deployed|maintained|administered|operated|oversaw)|do not use)\b'
PREPARING = r'\b(?:preparing(?: for)?|đang ôn(?: thi)?|ôn thi|chuẩn bị thi)\b'
LEARNING = r'\b(?:currently learning|learning|đang học|đang tìm hiểu|tự học)\b'
ASPIRATION = r'\b(?:mong muốn|định hướng|aspire|aspiring|want to|aim to)\b'
OBTAINED = r'\b(?:obtained|achieved|awarded|certified|earned|passed|đã đạt|đã có|đạt chứng chỉ|tốt nghiệp|graduated|completed)\b'
USE = r'\b(?:using|used|built|developed|implemented|configured|deployed|maintained|administered|operated|oversaw|worked (?:with|on)|analy[sz]ed|gathered|coordinated|organized|designed|automated|led|managed|wrote|collected|hỗ trợ|sử dụng|dùng|xây dựng|phát triển|triển khai|tích hợp|viết|làm việc với|phân tích|thu thập|điều phối|tổ chức|thiết kế|tự động hóa|quản lý)\b'
CUE = re.compile('|'.join(f'(?:{p})' for p in (NEGATION, LIMITED, PREPARING, LEARNING, ASPIRATION, OBTAINED, USE)), re.I)


def governing_cue(text: str, mention_start: int, mention_end: int) -> str:
    # An attached suffix belongs to this mention, never to the next list item.
    # Look only at the immediately following assertion phrase, not the whole line.
    suffix = text[mention_end:]
    attached = re.match(r"[ \t]*(?:\(([^()\n]{0,100})\)|:[ \t]*([^,;\n.]{0,100})|([^,;\n.]{0,100}))", suffix)
    suffix_cue = ''
    if attached:
        phrase = next((part for part in attached.groups() if part is not None), '')
        match = CUE.match(phrase.lstrip())
        if match:
            suffix_cue = match.group()

    prefix = text[:mention_start]
    boundary = list(re.finditer(r';|\n|\.(?=\s)|\b(?:but|nhưng)\b', prefix, re.I))
    local_start = boundary[-1].end() if boundary else 0
    # Parenthetical/colon assertions are mention-local. Ordinary shared cues
    # such as "never used Python, Docker" still govern the whole plain list.
    scope_start = local_start
    for comma in re.finditer(',', prefix[scope_start:]):
        absolute = scope_start + comma.end()
        preceding = prefix[local_start:absolute - 1]
        if ')' in preceding or re.search(r':\s*(?:' + CUE.pattern + r')\s*$', preceding, re.I):
            local_start = absolute
    local = text[local_start:mention_start]
    local = re.sub(r'\([^()]*\)', lambda match: ' ' * len(match.group()), local)
    cues = list(CUE.finditer(local))
    cues = [match for match in cues if not (
        match.group().casefold() == 'learning'
        and re.search(r'\b(?!i\b|we\b|am\b|are\b|is\b|started\b|began\b)\w+\s+$', local[:match.start()], re.I)
    )]
    cue = cues[-1].group() if cues else ''
    # Nested verbs remain governed by the preceding assertion.
    if len(cues) > 1 and re.fullmatch(USE, cue, re.I):
        previous = cues[-2]
        between = local[previous.end():cues[-1].start()]
        if re.fullmatch(r'\s*(?:to\s*)?', between):
            cue = previous.group()
    # Negative/limited/learning intent beats positive owning/usage context.
    restrictive = '|'.join((NEGATION, LIMITED, PREPARING, LEARNING, ASPIRATION))
    if suffix_cue and (re.fullmatch(restrictive, suffix_cue, re.I) or not cue):
        cue = suffix_cue
    return cue


def limited_proficiency(text: str, mention_start: int, mention_end: int) -> bool:
    return bool(re.fullmatch(LIMITED, governing_cue(text, mention_start, mention_end), re.I))


def detect(text: str, mention_start: int, mention_end: int, section: str, kind: str) -> A:
    cue = governing_cue(text, mention_start, mention_end)
    local = text[:mention_end]
    from app.services.driver_licenses import license_spans
    license_context=kind=='CERTIFICATION' and any(a<=mention_start and mention_end<=b for a,b,_ in license_spans(text))
    prefix=text[:mention_start]
    if license_context and re.match(r'(?i)\s*(?:[:(]\s*)?(?:chưa có|chưa đạt|không có|not obtained|not held)\b',text[mention_end:]):
        return A.NEGATED
    if license_context and re.search(r'(?i)\b(?:chưa có|không có|không sở hữu|do not hold|does not hold|no|without)\s*$',prefix):
        return A.NEGATED
    if re.fullmatch(LIMITED, cue, re.I):
        return A.UNKNOWN
    if re.search(NEGATION, cue, re.I):
        return A.NEGATED
    if kind == 'CERTIFICATION' and re.search(PREPARING, cue, re.I):
        return A.PREPARING
    if re.search(LEARNING, cue, re.I):
        return A.STUDYING if kind in ('DEGREE', 'MAJOR') and section == 'EDUCATION' else A.LEARNING
    if re.search(ASPIRATION, cue, re.I) or section == 'CAREER_OBJECTIVE':
        return A.ASPIRATIONAL
    if kind in ('CERTIFICATION', 'DEGREE', 'MAJOR') and re.search(OBTAINED, cue, re.I):
        return A.OBTAINED
    if license_context and re.search(r'(?i)\b(?:có|sở hữu|holds?|have)\s*$',prefix):
        return A.OBTAINED
    if kind == 'CERTIFICATION' and section == 'CERTIFICATIONS':
        return A.OBTAINED
    if section in ('WORK_EXPERIENCE', 'PROJECTS') and re.search(USE, cue, re.I):
        return A.USED
    # A self-description in the profile summary ('Năng động, có trách nhiệm')
    # states a personal quality; technical claims there keep their own rule.
    if kind == 'SOFT_SKILL' and section == 'SUMMARY':
        return A.STATED
    if section in ('SKILLS', 'LANGUAGES') or re.search(r'\b(?:know|proficient|thành thạo|biết|có kinh nghiệm)\b', local, re.I):
        return A.STATED
    return A.UNKNOWN


def employment_type(text: str) -> EmploymentType:
    patterns = {
        # Unaccented forms ('thuc tap', 'ban thoi gian') occur in OCR output and
        # unaccented typing; they carry the same employment type.
        EmploymentType.INTERNSHIP: r'\bintern(?:ship)?\b|thực tập|\bthuc tap\b',
        EmploymentType.FREELANCE: r'\bfreelanc(?:e|er)\b',
        EmploymentType.PART_TIME: r'\bpart[- ]?time\b|bán thời gian|\bban thoi gian\b',
        EmploymentType.FULL_TIME: r'\bfull[- ]?time\b|toàn thời gian|\btoan thoi gian\b',
        EmploymentType.CONTRACT: r'\bcontract(?:or)?\b|hợp đồng',
    }
    found = [kind for kind, pattern in patterns.items() if re.search(pattern, text, re.I)]
    return found[0] if len(found) == 1 else EmploymentType.UNKNOWN


def narrative_assertion(text, mentions=()):
    """Conservative paragraph authority; names containing Learning are not cues."""
    states={m.assertion for m in mentions if m.assertion != A.UNKNOWN}
    if states & {A.NEGATED,A.LEARNING,A.ASPIRATIONAL}:
        return next(iter(states)) if len(states)==1 else A.UNKNOWN
    if re.search(NEGATION,text,re.I):
        return A.NEGATED
    prefix=r'^\s*(?:(?:I|We|Tôi|Chúng tôi)\s+)?'
    if re.search(prefix+'(?:'+LEARNING+')',text,re.I):return A.LEARNING
    if re.search(prefix+'(?:'+ASPIRATION+')',text,re.I):return A.ASPIRATIONAL
    return A.USED if re.search(USE,text,re.I) else A.UNKNOWN

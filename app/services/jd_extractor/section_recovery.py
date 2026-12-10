"""Conservative, source-only recovery of an unheaded applicant paragraph."""
from dataclasses import dataclass,asdict
import re

ANCHOR=re.compile(r'(?i)^(?:Có\s+(?:tối thiểu|ít nhất)\s+\d+(?:[.,]\d+)?\s+(?:năm|tháng)\s+kinh nghiệm|Có\s+kinh nghiệm|Proven\s+work\s+experience)\b')
SUPPORT=re.compile(r'(?i)^(?:thành thạo|thông thạo|có kinh nghiệm|có kiến thức|nắm vững|tốt nghiệp|proficient\s+(?:in|with)|experience\s+with)\b')
BULLET=re.compile(r'^\s*(?:[-*+•●▪◦]\s*|\d+[.)]\s*|\d+\s+[-–—]\s+)?')
BENEFIT_START=re.compile(r'(?i)^(?:mức lương|lương|salary|compensation)\b')


def experience_head(text):
    from app.services.source_quantities import DURATION
    value = text[BULLET.match(text).end():]
    value = re.sub(r'(?i)^có\s+', '', value)
    quantity = DURATION.match(value)
    claim = re.match(r'(?i)\s*(?:of\s+)?(?:(?:relevant|professional|commercial)\s+)?'
                     r'(?:experience|kinh nghiệm)\b', value[quantity.end():]) if quantity else None
    return (quantity, value[quantity.end()+claim.end():]) if claim else (None, '')


def future_experience_offer(text):
    quantity, tail = experience_head(text)
    return bool(quantity and re.match(r'(?i)\s+(?:(?:will|can|may)\s+be\s+(?:gained|acquired|provided|offered)'
                                     r'|sẽ\s+(?:được\s+)?(?:tích lũy|cung cấp))\b', tail))


def explicit_experience_threshold(text):
    """A source-stated lower bound qualifies this statement, not its neighbors."""
    quantity, _ = experience_head(text)
    if quantity is None or quantity['prefix'].casefold().strip().rstrip(',') not in {
        '>=', '≥', '>', 'từ', 'ít nhất', 'tối thiểu', 'at least', 'at minimum',
        'minimum', 'minimum of', 'more than', 'over', 'trên', 'hơn',
    }:
        return False
    return not future_experience_offer(text)

@dataclass(frozen=True)
class ApplicantParagraph:
    start:int
    end:int
    anchor_start:int
    anchor_end:int
    support_start:int
    support_end:int
    policy:str='CORROBORATED_APPLICANT_PARAGRAPH_V2'

    def details(self):return asdict(self)


def applicant_paragraph(text,start,is_heading,is_benefit):
    """Require an applicant-experience anchor plus another local applicant cue.

    No taxonomy lookup, title assumption or isolated skill name can open scope.
    Blank paragraphs, headings and employer offers terminate the inferred unit.
    """
    window=text[start:start+1200]
    gap=re.search(r'\r?\n[ \t]*\r?\n',window)
    stop=gap.start() if gap else len(window)
    if start+len(window)<len(text) and not gap:
        stop=max(window.rfind('\n'),0)
    window=window[:stop]
    lines=list(re.finditer(r'[^\r\n]+',window))
    if not lines:return None
    body=lines[0].group();left=BULLET.match(body).end()
    anchor=ANCHOR.match(body[left:])
    if is_benefit(body[left:]):return None
    if not anchor and explicit_experience_threshold(body[left:]):
        anchor=re.match(r'(?i).*?(?:kinh nghiệm|experience)\b',body[left:])
    if not anchor:return None
    support=None;end=start+len(window)
    for line in lines[1:]:
        value=line.group();left=BULLET.match(value).end();body=value[left:]
        if is_heading(body) or (':' in body and is_heading(body.split(':',1)[0])) or is_benefit(body) or BENEFIT_START.match(body):
            end=start+line.start();break
        if support is None:
            hit=SUPPORT.match(body)
            if hit:support=(start+line.start()+left,start+line.start()+left+hit.end())
    if support is None:return None
    from .preference_scope import split_preference
    for line in text[start:end].splitlines():
        value=line[BULLET.match(line).end():]
        if re.search(r'(?i)\(\s*(?:hoặc|or)\b[^()]*\b(?:lợi thế|preferred|a plus)\b',value) and not split_preference(value):
            return None
    return ApplicantParagraph(start,end,start+lines[0].start()+BULLET.match(lines[0].group()).end(),
        start+lines[0].start()+BULLET.match(lines[0].group()).end()+anchor.end(),*support)


def applicant_statement(text):
    """Only source-cued applicant statements inherit an inferred paragraph.

    Bare duties keep their previous informational state. Explicit requirements
    sections retain their existing interpretation and are not filtered here.
    """
    value=text[BULLET.match(text).end():]
    if ANCHOR.match(value) or SUPPORT.match(value) or explicit_experience_threshold(value):return True
    if re.match(r'(?i)^(?:có\s+(?:khả năng|kỹ năng|kĩ năng|trách nhiệm|hiểu biết|tư duy|tinh thần)|'
                r'kinh nghiệm|kiến thức|hiểu rõ|hiểu biết|sử dụng tốt|'
                r'chịu(?: được)? áp lực|làm việc độc lập|ưu tiên|preferred|nếu biết)\b',value):return True
    return ':' in value and bool(SUPPORT.match(value.split(':',1)[1].lstrip()))

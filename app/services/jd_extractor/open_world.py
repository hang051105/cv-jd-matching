"""Conservative source slots: detection does not require taxonomy membership."""
import re
from dataclasses import dataclass
from .cues import LEAD_IN, ASCII_NAME, ASCII_STOP

@dataclass(frozen=True)
class Slot:
    start: int
    end: int
    kind: str | None = None

CUE = re.compile(r'(?i)\b(?:(?:có\s+)?hiểu biết(?:\s+(?:về|với|trong))?|am hiểu|có kiến thức về|knowledge of|ability to|able to|có kỹ năng|có kĩ năng|có tư duy|có khả năng|khả năng|biết(?: sử dụng)?|thành thạo|sử dụng(?: tốt)?)\s+')
PRACTICAL = re.compile(r'(?i)\b(?:đã từng|từng|have built|previously built)\s+(?:tự\s+)?(?:xây dựng|phát triển|thiết kế|built|developed)\s+')
LIST = re.compile(r'\s*(?:,|/|\b(?:và|hoặc|hay|and|or)\b)\s*', re.I)
from app.services.source_actions import VERBS

# Discovery and admission share morphology; verbs never become product aliases.
ACTION_HEAD = re.compile(r'(?i)(?:tư duy\s+)?(?:' + '|'.join(pattern for action, pattern in VERBS
                         if action not in {'TRAIN', 'COACH', 'ACCEPT'})
                         + r'|sử dụng|us(?:e|es|ed|ing)|xử lý|biến|tổ chức|organize|transform|process|automate)\b')

def typed_programming_frame(text,known_ranges):
    """A named language list is the object; its purpose is contextual source."""
    frame=re.search(r'(?i)\b(?:code|coding|program(?:ming)?|lập trình|viết mã)(?:\s+(?:cơ bản|basic))?'
        r'\s+(?:với|bằng|with|using|in)\s+(?:(?:các|the)\s+)?(?:(?:programming|query)\s+)?'
        r'(?:ngôn ngữ|languages?)(?:\s+(?:query|truy vấn|lập trình))?(?:\s+(?:như|such as))?\s*',text)
    if not frame:return None
    purpose=re.search(r'(?i)\b(?:để|nhằm|in order to|for)\b',text[frame.end():])
    end=frame.end()+purpose.start() if purpose else len(text)
    names=[(a,b) for a,b in known_ranges if frame.end()<=a<b<=end]
    if not names:return None
    # Do not consume a new, independently cued requirement after the purpose.
    after=re.search(r'(?i)\b(?:must|should|phải|cần|yêu cầu|thành thạo)\b',text[end:])
    stop=end+after.start() if after else len(text)
    return frame.start(),frame.end(),end,stop,names

# 'Strong understanding of:' / 'Strong expertise in:' followed by one item per
# line. Each short line is a list member (taxonomy lookup and admission decide
# its identity); a sentence line is not.
LIST_INTRO = re.compile(r'(?im)^[^\n:]*\b(?:understanding|knowledge|expertise|experience|familiar(?:ity)?|'
                        r'proficien(?:t|cy)|skills?|hiểu biết|kiến thức|thành thạo|kinh nghiệm|kỹ năng|kĩ năng)\b'
                        r'[^\n:]*:[ \t]*$')


def line_list_slots(text):
    intro = LIST_INTRO.search(text)
    if not intro:
        return []
    result = []
    position = intro.end()
    for line in text[intro.end():].split('\n'):
        start = position + len(line) - len(line.lstrip())
        position += len(line) + 1
        value = line.strip()
        if not value:
            continue
        if len(value.split()) > 6 or value.endswith(('.', ':')) or not any(c.isalpha() for c in value):
            break  # a sentence or a new list head ends the enumeration
        # 'Regression, Ad-hoc testing' holds two members on one line.
        for piece in re.finditer(r'[^,;]+', value):
            item = piece.group()
            a = start + piece.start() + len(item) - len(item.lstrip())
            b = start + piece.start() + len(item.rstrip())
            if b > a and any(c.isalpha() for c in item):
                result.append(Slot(a, b, None))
    return result


def slots(text, known_ranges=(), *, typed_ranges=()):
    listed = line_list_slots(text)
    if listed:
        return listed
    # Explicit personal-quality predicates without named technical objects.
    # Detection supplies a source-owned soft-skill phrase, never a new concept
    # or permission to score an unreviewed custom requirement.
    trait=re.match(r'(?i)^\s*(?:(?:a|an)\s+)?(?:(?:strong|excellent)\s+)?'
                   r'(?:commitment\s+to\s+(?:quality|continuous learning|professional development)|attention\s+to\s+detail)\b',text)
    if trait and not known_ranges and not typed_ranges and not re.search(r'[;:\n]|\d',text):
        a=len(text)-len(text.lstrip())
        article=re.match(r'(?i)(?:a|an)\s+',text[a:])
        if article:a+=article.end()
        b=len(text.rstrip(' .'))
        if 0<b-a<=160:return [Slot(a,b,'SOFT_SKILL')]
    # Cognitive how-to predicates own their action and arguments; they are
    # capabilities even when no technology label is present in the taxonomy.
    how_to=re.match(r'(?i)\s*(?:hiểu cách|understand(?:ing)? how to)\s+(.+?)[.\s]*$',text)
    if how_to:return [Slot(how_to.start(1),how_to.end(1),'CAPABILITY')]
    practical = PRACTICAL.search(text)
    cue = practical or CUE.search(text)
    relaxed = False
    if cue is None:
        # Siblings of an existing entity only in an explicit coordinated list.
        if not known_ranges or not LIST.search(text) or re.search(r'[():;]', text):
            return []
        first = min(a for a,b in known_ranges)
        start = min(LEAD_IN.match(text).end(), first)
        relaxed = first != 0
    else:
        start = cue.end()
        if re.fullmatch(r'(?i)có tư duy\s+', cue.group()):
            start = cue.start() + len('Có ')
    end = len(text.rstrip(' .'))
    suffix = re.search(r'(?i)\s+(?:là (?:lợi thế|điểm cộng)|is (?:preferred|a plus)|có thể demo)\b',text[start:end])
    if suffix:
        end = start + suffix.start()
    body = text[start:end]
    capability = cue and re.search(r'khả năng|ability|able to|tư duy', cue.group(), re.I)
    action = ACTION_HEAD.match(body)
    named_head=any(a<=start<b for a,b in known_ranges)
    from app.services.source_candidates import LEAD
    first_name=min((a for a,b in known_ranges if start<=a<end),default=start)
    name_prefix=text[start:first_name]
    usage_head=bool(name_prefix and (LEAD.fullmatch(name_prefix)
        or re.fullmatch(r'(?i)\s*(?:use|using|work(?:ing)? with|làm việc với|sử dụng|làm được(?: cả)?)\s+',name_prefix)))
    typed_instrument=bool(re.fullmatch(r'(?i)\s*(?:code|coding|program(?:ming)?|lập trình|viết mã)'
        r'(?:\s+(?:cơ bản|basic))?\s+(?:với|bằng|with|using|in)\s+'
        r'(?:(?:các|the)\s+)?(?:(?:programming|query)\s+)?(?:ngôn ngữ|languages?)'
        r'(?:\s+(?:query|truy vấn|lập trình))?(?:\s+(?:như|such as))?\s*',name_prefix))
    usage_head=usage_head or typed_instrument
    if usage_head:
        # The use predicate qualifies its named objects; it is not a second
        # action requirement. Enumerate from the first object, keeping unknown
        # siblings available to discovery/admission.
        start=first_name
        body=text[start:end]
        capability=False
        action=None
    action_cue=cue and re.search(r'khả năng|ability|able to',cue.group(),re.I)
    protected_type=any(start<=a<b<=end for a,b in typed_ranges)
    if capability and not protected_type and not usage_head and (not known_ranges or action_cue and not named_head):
        # An ability owns an action phrase even when its verb is unseen.
        # Coordinated verbs/adverbs are not a list of technology identifiers.
        # Keep explicit top-level alternatives as alternatives, not one atom.
        from app.services.source_candidates import top_level_separators
        choices=[m for m in top_level_separators(text,start,end)
                 if m.group().strip().casefold() in ('or','hoặc','hay')]
        cuts=[start,*[m.end() for m in choices]]
        stops=[*[m.start() for m in choices],end]
        return [Slot(a+len(text[a:b])-len(text[a:b].lstrip()),
                     a+len(text[a:b].rstrip()),'CAPABILITY')
                for a,b in zip(cuts,stops) if text[a:b].strip()]
    # Verb coordination inside one capability is not an entity enumeration.
    if capability and action and not named_head and not protected_type:
        return [Slot(start,end,'CAPABILITY')]
    # A reviewed compound name may contain a conjunction or slash. Preserve
    # its span; only separators outside approved names enumerate siblings.
    separators = [m for m in LIST.finditer(text,start,end)
        if not any(a < m.start() < b for a,b in known_ranges)
        and not (m.group().strip() == '/' and re.search(r'(?i)sản phẩm\s*$', text[start:m.start()])
                 and re.match(r'(?i)\s*ứng dụng\b', text[m.end():end]))]
    if not separators:
        # A short explicit mindset/capability is an owned phrase, not a nested role.
        # The English ability cues establish the same source predicate as the
        # Vietnamese cue. Without known arguments, preserve that predicate
        # instead of emitting an empty clause merely because its verb is new.
        # Known labels retain their specific typing rather than being replaced
        # by a speculative whole-phrase capability.
        owned = cue and not usage_head and not protected_type and (re.search(r'tư duy|khả năng',cue.group(),re.I)
                         or capability and not known_ranges)
        return [Slot(start,end,'CAPABILITY')] if owned else []
    boundaries = [start,*[m.end() for m in separators]]
    stops = [*[m.start() for m in separators],end]
    result=[]
    for a,b in zip(boundaries,stops):
        a += len(text[a:b])-len(text[a:b].lstrip())
        b = a+len(text[a:b].rstrip(' .)('))
        value=text[a:b]
        if (not value or len(value)>160 or not any(char.isalpha() for char in value)
                or re.fullmatch(r'(?i)(?:các?\s+)?(?:công cụ|phương pháp|ngành)\s+(?:tương tự|liên quan)', value)):
            continue
        kind = 'CAPABILITY' if practical or (re.match(r'(?:[Tt]ư duy\s+[A-Z][A-Za-z]+)\b',value) or re.match(r'(?i)(?:mindset|logic(?=\s+\S))\b',value)) else None
        if relaxed and kind is None and not any(a <= x and y <= b for x,y in known_ranges):
            if not ASCII_NAME.fullmatch(value) or value.casefold() in ASCII_STOP:
                continue
        # Do not expand a loose introductory sentence into arbitrary nouns.
        if kind is None and not cue and not any(a<=x and y<=b for x,y in known_ranges) and len(value.split())>6:
            continue
        result.append(Slot(a,b,kind))
    return result if len(result)>1 else []

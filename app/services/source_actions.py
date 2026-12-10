"""Composable source action frames, not technology aliases or scoring weights.

Verb morphology supplies an action; the entire object, context and purpose
remain source literals. Missing objects and disjunctive actions are represented
but deliberately cannot supply automatic scoring proof.
"""
from dataclasses import asdict, dataclass
import re
import unicodedata


POLICY = 'SOURCE_ACTION_FRAME_V1'
VERBS = (
    ('CONVEY', r'convey(?:s|ed|ing)?'),
    ('WORK', r'work(?:s|ed|ing)?'),
    ('ANALYZE', r'phân tích|analy[sz](?:e|ed|ing)'),
    ('DESIGN', r'thiết kế|design(?:ed|ing)?'),
    ('BUILD', r'xây dựng|build(?:ing)?|built'),
    ('DEPLOY', r'triển khai|deploy(?:ed|ing)?|implement(?:ed|ing)?'),
    ('ACCEPT', r'nghiệm thu'),
    ('OPTIMIZE', r'tối ưu(?: hóa)?|optimi[sz](?:e|ed|ing)'),
    ('WRITE', r'viết|write|writing|wrote'),
    ('MANAGE', r'quản lý|manage|managed|managing'),
    ('TRAIN', r'đào tạo|train(?:ed|ing)?'),
    ('COACH', r'huấn luyện|coach(?:ed|ing)?'),
    ('SOLVE', r'giải quyết|solve|solved|solving'),
    ('DEVELOP', r'phát triển|develop(?:s|ed|ing)?'),
    ('CONFIGURE', r'cấu hình|configur(?:e|es|ed|ing)'),
    ('INTEGRATE', r'tích hợp|integrat(?:e|es|ed|ing)'),
    ('MAINTAIN', r'bảo trì|maintain(?:s|ed|ing)?'),
    ('OPERATE', r'vận hành|operat(?:e|es|ed|ing)'),
)
ACTION = re.compile('|'.join(f'(?P<V{i}>{v})(?!\\w)' for i, (_,v) in enumerate(VERBS)), re.I)
LEAD = re.compile(r'(?i)^\s*(?:(?:có\s+)?(?:kỹ năng|kĩ năng|khả năng|kinh nghiệm)(?:\s+thực tế)?(?:\s+(?:về|trong))?'
                  r'|(?:the\s+)?ability\s+to|able\s+to|skills?\s+(?:in|at)'
                  r'|(?:(?:proven|hands-on|practical)\s+)?experience(?:d)?(?:\s+working)?\s+(?:in|with))\s*:?\s*')
KNOWLEDGE_LEAD = re.compile(r'(?i)^\s*(?:(?:có\s+)?(?:kiến thức|hiểu biết)(?:\s+(?:về|trong))?'
                            r'|knowledge\s+of|understanding\s+of)\s*:?\s*')
PREFERENCE = re.compile(r'(?i)\s+(?:là\s+(?:một\s+)?(?:lợi thế|điểm cộng)|is\s+(?:a plus|an advantage|preferred))\s*[.!]?\s*$')


def identity(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


@dataclass(frozen=True)
class ActionFrame:
    start: int
    end: int
    actions: tuple[str, ...]
    operator: str
    object_text: str
    purpose: str
    context: str
    action_spans: tuple[tuple[int, int], ...]
    object_start: int
    object_end: int
    category: str = 'technical'
    modality: str = 'ABILITY'
    policy: str = POLICY

    def details(self):
        value = asdict(self)
        value['actions'] = list(self.actions)
        return value

    @property
    def provable(self):
        scope=' '.join((self.object_text,self.context,self.purpose))
        if self.category == 'soft_skill' and self.actions == ('CONVEY',):
            # 'Complex' stays in the literal object identity; it is never
            # discarded to grant generic communication evidence full credit.
            scope=re.sub(r'(?i)\bcomplex\b',' ',scope)
        # Literal identity is not a parser for another sentence, a counted
        # obligation or a conditional. Preserve those frames for review.
        return bool(self.modality=='ABILITY' and self.object_text and self.operator == 'ALL_OF' and self.end-self.start <= 600
                    and not re.search(r'(?i)[;:!?\n\d]|\.(?=\s)|\b(?:not|no|without|unless|if|when|whenever|không|chưa|nếu|khi|must|required|phải|or|hoặc|hay|either|complex|advanced|excellent|phức tạp|chuyên sâu|nâng cao|tối thiểu|ít nhất|at least|at most|more than|less than|one|two|three|four|five|six|seven|eight|nine|ten|hai|ba|bốn|năm)\b',scope))


def action_frame(text, *, include_knowledge=False):
    if re.match(r'(?i)^\s*(?:no|not|without|không|chưa)\b', text): return None
    a, b = len(text)-len(text.lstrip()), len(text.rstrip(' .;'))
    preference = PREFERENCE.search(text)
    if preference: b = preference.start()
    lead = LEAD.match(text[a:b])
    modality='EXPERIENCE' if lead and re.search(r'(?i)kinh nghiệm|experience',lead.group()) else 'ABILITY'
    if not lead and include_knowledge:
        lead = KNOWLEDGE_LEAD.match(text[a:b])
        if lead: modality = 'KNOWLEDGE'
    if lead: a += lead.end()
    agency_text = ''
    if lead and modality == 'ABILITY':
        agency = re.match(r'(?i)(?:tự|chủ động)\s+', text[a:b])
        if agency:
            agency_text = agency.group().strip()
            a += agency.end()
    past = re.match(r'(?i)(?:(?:I|we)\s+|(?:đã|từng)\s+)', text[a:b])
    if past: a += past.end()
    actions, spans, connectors = [], [], []
    cursor = a
    while True:
        verb = ACTION.match(text, cursor, b)
        if not verb: return None
        actions.append(VERBS[int(verb.lastgroup[1:])][0]); spans.append(verb.span())
        cursor = verb.end()
        connector = re.match(r'(?i)(?:\s*,\s*(?:(and|và|or|hoặc)\s+)?|\s+(and|và|or|hoặc)\s+)', text[cursor:b])
        if connector and ACTION.match(text, cursor+connector.end(), b):
            connectors.append((connector[1] or connector[2] or ',').casefold()); cursor += connector.end()
            continue
        break
    if not actions: return None
    object_start = cursor + len(text[cursor:b])-len(text[cursor:b].lstrip())
    object_end = b
    purpose, context = '', agency_text
    purpose_cue = re.search(r'(?i)\s+(?:để|nhằm|in order to)\s+', text[object_start:b])
    if purpose_cue:
        object_end = object_start+purpose_cue.start()
        purpose = text[object_start+purpose_cue.end():b].strip()
        if not purpose: return None
    context_cue = re.search(r'(?i)\s+(?:trong môi trường|within the environment of|in the context of)\s+', text[object_start:object_end])
    if context_cue:
        context = ' '.join(filter(None, (context, text[object_start+context_cue.start():object_end].strip())))
        object_end = object_start+context_cue.start()
    obj = text[object_start:object_end].strip()
    # A malformed coordination is not an object we can safely prove.
    if re.match(r'(?i)^(?:and|or|và|hoặc)\b', obj): return None
    alternatives=any(c in ('or','hoặc') for c in connectors)
    conjunctions=any(c in ('and','và') for c in connectors)
    operator = ('AMBIGUOUS' if alternatives and conjunctions or ',' in connectors and not (alternatives or conjunctions)
                else 'ANY_OF' if alternatives else 'ALL_OF')
    people=bool(re.search(r'(?i)\b(?:nhân viên|đội ngũ|thành viên|employees?|people|team|staff|members?)\b',obj))
    soft=(people and set(actions)<={'TRAIN','COACH'}
          or actions==['CONVEY'] and bool(re.match(r'(?i)(?:complex\s+)?(?:ideas|information|messages)\b',obj))
          or actions==['WORK'] and bool(re.fullmatch(r'(?i)(?:both\s+)?independently\s+and\s+collaboratively(?:\s+in\s+[^;.!?]+)?',obj)))
    # WORK is only an admitted action for interpersonal working style. A
    # generic 'work with Python' must retain its established skill semantics.
    if actions==['WORK'] and not soft:return None
    return ActionFrame(a,b,tuple(actions),operator,obj,purpose,context,tuple(spans),
                       object_start,object_end,'soft_skill' if soft else 'technical',modality)


def unquantified_experience(text):
    return re.fullmatch(r'(?i)\s*(?:có\s+)?(?P<vi>kinh nghiệm)\s+là\s+(?:một\s+)?(?:lợi thế|điểm cộng)[.!]?\s*'
        r'|\s*(?P<en>experience)\s+(?:is\s+)?(?:preferred|a plus|an advantage)[.!]?\s*', text)

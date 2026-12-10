"""Source-owned predicate grammar shared by extraction, validation and matching.

No taxonomy identities are invented. A proof describes an action and its object;
recognizing its object alone never proves the action.
"""
import re
import json
from dataclasses import dataclass, replace

POLICY='SOURCE_PREDICATE_OBJECT_V1'

@dataclass(frozen=True)
class Predicate:
    start:int
    end:int
    action:str
    object:str
    category:str='technical'
    purpose:str=''
    context:str=''
    modality:str='ABILITY'

    @property
    def key(self):
        key=self.action+':'+self.object
        key = key if not self.purpose and not self.context else key+':'+self.context+':'+self.purpose
        return 'EXPERIENCE:'+key if self.modality == 'EXPERIENCE' else key

# Grammar productions, not entity aliases. A whole compound is required.
PRODUCTIONS=(
 ('ANALYZE','REQUIREMENTS',r'(?:phân tích|analy[sz](?:e|ed|ing)|analysis of)\s+(?:các\s+)?(?:yêu cầu|requirements?)'),
 ('ANALYZE','BUSINESS_REQUIREMENTS',r'(?:phân tích|analy[sz](?:e|ed|ing)|analysis of)\s+(?:các\s+)?(?:yêu cầu nghiệp vụ|business requirements?)'),
 ('SOLVE','PROBLEMS',r'(?:giải quyết\s+(?:các\s+)?vấn đề|problem[- ]solving|solv(?:e|ed|ing)\s+(?:technical\s+)?problems?)'),
 ('WRITE','UNIT_TESTS',r'(?:viết\s+(?:các\s+)?(?:unit tests?|kiểm thử đơn vị)|writ(?:e|ing)\s+unit tests?|wrote\s+unit tests?)'),
 ('ANALYZE','DATA',r'(?:phân tích\s+dữ liệu|analy[sz](?:e|ed|ing)\s+data)'),
)
COMPOUNDS=re.compile('|'.join('(?P<P'+str(i)+'>'+p+')' for i,(_,_,p) in reversed(list(enumerate(PRODUCTIONS)))),re.I)
LEAD=re.compile(r'(?i)^\s*(?:(?:có|good|strong|excellent)\s+)?(?:(?:kỹ|kĩ|kị) năng|khả năng|ability to|able to|skills?(?:\s+(?:in|of|with))?)\s*:?\s*')
QUALITY=re.compile(r'(?i)\s+(?:tốt|thành thạo|hiệu quả|good|well|fluently|strong|excellent)(?=\s*(?:$|[.,;]|\b(?:và|hoặc|and|or)\b))')


def _legacy_predicates(text):
    found=[]
    for m in COMPOUNDS.finditer(text):
        # Do not recognize the middle of another word or a longer object name.
        if m.start() and (text[m.start()-1].isalnum() or text[m.start()-1]=='_'):continue
        if m.end()<len(text) and (text[m.end()].isalnum() or text[m.end()]=='_'):continue
        i=int(m.lastgroup[1:]);action,obj,_=PRODUCTIONS[i]
        found.append(Predicate(m.start(),m.end(),action,obj,'soft_skill' if action=='SOLVE' else 'technical'))
    return found


def predicates(text):
    found=_legacy_predicates(text)
    from .source_actions import action_frame,identity
    frame=action_frame(text)
    if frame is not None and frame.provable and (not found or frame.purpose or frame.context
            or len(found)==1 and found[0].start==frame.start and found[0].end<frame.end):
        return [Predicate(frame.start,frame.end,'+'.join(frame.actions),identity(frame.object_text),
                          frame.category,identity(frame.purpose),identity(frame.context))]
    return found


def _legacy_predicate(text):
    a=len(text)-len(text.lstrip());b=len(text.rstrip(' .;'))
    past=re.match(r'(?i)(?:(?:I|we)\s+|(?:đã|từng)\s+)',text[a:b])
    if past:a+=past.end()
    core=text[a:b];lead=LEAD.match(core)
    if lead:a+=lead.end();core=text[a:b]
    matches=_legacy_predicates(core)
    if len(matches)!=1 or matches[0].start!=0:return None
    m=matches[0];tail=core[m.end:]
    if tail and not re.fullmatch(r'(?i)\s+(?:tốt|thành thạo|hiệu quả|well|good|excellent)',tail):return None
    return Predicate(a,a+m.end,m.action,m.object,m.category)


def whole_predicate(text):
    legacy=_legacy_predicate(text)
    if legacy is not None:return legacy
    from .source_actions import action_frame,identity
    frame=action_frame(text)
    if frame is None or not frame.provable:return None
    return Predicate(frame.start,frame.end,'+'.join(frame.actions),identity(frame.object_text),
                     frame.category,identity(frame.purpose),identity(frame.context))


def experience_predicate(text, start, end):
    """A bounded experience action needs actual local usage at matching time.

    Reuse the ability grammar's structural restrictions, without changing the
    source modality. Quantities, disjunctions and extra conditions stay out.
    """
    from .source_actions import action_frame
    frame = action_frame(text)
    if (frame is None or frame.modality != 'EXPERIENCE' or (frame.start, frame.end) != (start, end)
            or not replace(frame, modality='ABILITY').provable):
        return None
    predicate = whole_predicate(text[start:end])
    return replace(predicate, start=start, end=end, modality='EXPERIENCE') if predicate else None


def atom_proof(value,atom):
    if (atom.category not in ('technical','soft_skill') or atom.unsupported_scope or atom.selected_concept_id
            or atom.numeric_constraint or atom.experience_constraint or atom.skill_duration
            or atom.qualifier!='NORMAL' or len(atom.mention_ids)!=1):return None
    target=next((m for m in value.mentions if m.id==atom.mention_ids[0]),None)
    if target is None or target.entity_type!='CAPABILITY' or target.concept_id is not None:return None
    p=whole_predicate(target.surface)
    if p is None or p.category!=atom.category:return None
    for clause in value.requirement_clauses:
        def leaf(n):return [n.atom_id] if n.type=='ATOM' else [i for c in n.children for i in leaf(c)]
        if clause.requiredness not in ('REQUIRED','PREFERRED') or atom.id not in leaf(clause.expression):continue
        from app.services.source_quantities import DURATION
        if any(DURATION.search(ev.text) for ev in clause.evidence):continue
        for ev in clause.evidence:
            start=target.evidence.start-ev.start;end=target.evidence.end-ev.start
            if 0<=start<end<=len(ev.text) and ev.text[start:end]==target.surface:
                from .source_actions import action_frame
                source_frame = action_frame(ev.text, include_knowledge=True)
                if source_frame and source_frame.modality == 'EXPERIENCE':
                    proof = experience_predicate(ev.text, start, end)
                    return proof if proof and proof.category == atom.category else None
                if source_frame and source_frame.modality == 'KNOWLEDGE':
                    return None
                # Split evidence must never erase an experience/knowledge lead.
                # Metadata may reject proof; only literal source can supply it.
                try:
                    mode = json.loads(target.detection_metadata.get('source_action_frame', '{}')).get('modality')
                except (ValueError, TypeError, AttributeError):
                    return None
                if mode in ('EXPERIENCE', 'KNOWLEDGE'):
                    return None
                return p
    return None


def candidate_proves(required,candidate):
    p=whole_predicate(candidate.surface)
    if (p is None or p.action!=required.action or p.purpose!=required.purpose
            or p.context!=required.context):return False
    return p.object==required.object or (required.object=='REQUIREMENTS' and p.object=='BUSINESS_REQUIREMENTS')

def owned_modifiers(text,owners):
    """Yield modifiers only when an independently recognized owner is adjacent."""
    for start,end,kind,identifier in owners:
        if kind not in ('SOFT_SKILL','LANGUAGE'):continue
        m=QUALITY.match(text,end)
        if m:yield m.start(),m.end(),identifier
        lead=re.search(r'(?i)\b(?:good|strong|excellent)\s+$',text[:start])
        if lead:yield lead.start(),lead.end(),identifier

def explicit_past_predicate(text):
    """Short CV statements need an actual past-tense action, not a title noun."""
    return whole_predicate(text) is not None and bool(re.match(r'(?i)^\s*(?:(?:I|we)\s+)?(?:analy[sz]ed|solved|wrote|designed|built|deployed|implemented|optimized|optimised|managed|trained|coached|developed|configured|integrated|maintained|operated|đã|từng)\b',text))

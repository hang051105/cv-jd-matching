"""Pure source-scoped illustrative relations shared by extraction and matching."""
import re

ONE_OF = re.compile(
    r'\b(?:một trong(?: các)?|one of|at least one of|'
    r'ít nhất\s+(?:một|1)(?=\s+(?:ngôn ngữ|công cụ|framework|nền tảng)'
    r'(?:[ \t]+[\w-]+){0,3}[ \t]+như\b))\b', re.I)
EXAMPLE_INTRO = re.compile(r'\b(?:như|chẳng hạn|ví dụ|such as|for example)\b\s*:?', re.I)


def illustrative_relation(text,mentions,origin=0):
    """Attach a self-contained example list to its explicitly named head.

    An explicit one-of/count, unknown head, mixed types or a following predicate
    retains the existing interpretation. No example-to-head equivalence follows.
    """
    intros=list(EXAMPLE_INTRO.finditer(text))
    if len(intros)!=1 or ONE_OF.search(text):return None
    intro=intros[0]
    if re.search(r'(?i)\b(?:at least|minimum|ít nhất|tối thiểu)\s+\w+\s+(?:of|trong)\b',text[:intro.start()]):return None
    if re.search(r'(?i)(?:,|;|\b(?:and|và))\s*(?:(?:have|có)\s+)?'
                 r'(?:experience|kinh nghiệm|knowledge|kiến thức|khả năng|ability to|proficient|thành thạo|must|need|biết)\b',text[intro.end():]):return None
    if any(m.entity_type!='TECHNICAL_SKILL' for m in mentions):return None
    before=[m for m in mentions if m.evidence.start-origin<intro.start()]
    after=[m for m in mentions if m.evidence.start-origin>=intro.end()]
    if len(before)!=1 or not before[0].concept_id or not after:return None
    head=before[0]
    if text[head.evidence.end-origin:intro.start()].strip():return None
    if len(before)+len(after)!=len(mentions):return None
    return {'type':'ILLUSTRATIVE_ARGUMENTS','owner_id':head.id,
            'argument_ids':[m.id for m in after],
            'start':origin+intro.start(),'end':origin+len(text),
            'text':text[intro.start():], 'implies_equivalence':False}


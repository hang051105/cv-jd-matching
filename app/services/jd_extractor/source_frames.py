"""Private source grammar, built before recognition; never supplies taxonomy labels.

Only source grammar with a known consumer is explanatory. Unknown list members
remain unexplained even when another member is a recognized technology.
"""
from app.services.source_quantities import duration_unit
from dataclasses import dataclass, asdict
import re


@dataclass(frozen=True)
class SourceRegion:
    start: int
    end: int
    text: str
    role: str
    owner_id: str | None = None


@dataclass(frozen=True)
class SourceFrame:
    start: int
    end: int
    section: str
    regions: tuple[SourceRegion, ...]
    version: str = 'source-frame-3'

    def details(self):
        return {**asdict(self), 'regions': [asdict(region) for region in self.regions]}


def aligned_short_form(short, expanded):
    """Check a compact source label against one explicitly expanded word.

    This is only a local-definition grammar guard, never a global alias rule.
    The caller must also reject a conflicting recognized parenthetical entity.
    """
    if not re.fullmatch(r'[A-Z]{2,5}',short) or not re.fullmatch(r'[A-Za-z]+',expanded):return False
    if len(expanded)<2*len(short) or short[0].casefold()!=expanded[0].casefold():return False
    remaining=iter(expanded[1:].casefold())
    return all(any(char==letter for char in remaining) for letter in short[1:].casefold())


# A predicate and a plural class noun must precede a colon. A domain modifier
# belongs to the head, but no following member is included in its coverage.
LIST_HEAD = re.compile(
    r'(?ix)^\s*(?:thành\s+thạo|sử\s+dụng|có\s+kinh\s+nghiệm\s+(?:với|sử\s+dụng)|'
    r'proficient\s+(?:in|with)|experience\s+with)\s+'
    r'(?:(?:các|những|the|following)\s+)*'
    r'(?:phần\s+mềm|công\s+cụ|thư\s+viện|frameworks|tools|libraries|technologies)'
    r'(?:\s+[^:;.!?\n()]+)?\s*:'
)


def certificate_level_boundary(text, start, end):
    """A level suffix belongs to its source certificate, not a new bullet."""
    return bool(re.search(r'(?i)\bAWS\s+Certified\s+[^,;\n]{1,100}$',text[:start].rstrip())
                and re.match(r'(?i)(?:Associate|Professional|Specialty|Practitioner)\b',text[end:]))


def named_tool_list_context(text, start):
    """An explicit tool-list head types its members, not employment titles."""
    prefix=text[:start]
    if re.search(r'(?i)\b(?:(?<!such )as|vị trí|vai trò|role|position)\s+(?:an?\s+)?$',prefix):return False
    return bool(re.search(
        r'(?i)\b(?:tools?|công cụ|phần mềm|software|applications?)\b'
        r'[^;.!?\n]{0,180}(?::|\b(?:such as|like|including|như)\b)\s*[^;:!?]*$',prefix))


def degree_field_cue(text):
    """Return the field preposition, after a degree and its level modifier.

    The OR in 'degree or above in X' modifies degree level. Its field
    preposition starts the separate major obligation, never a degree choice.
    """
    match=re.search(r"(?i)\b(?:degrees?|diploma)\s*(?:\([^()\n]{0,60}\)\s*)?"
                    r"(?:(?:or|/)\s*(?:an?\s+)?(?:above|higher|"
                    r"(?:bachelor|master|doctoral|phd)(?:['\x27]s)?(?:\s+degree)?)\s*){0,4}"
                    r"(?P<field>in|of)\b",text)
    if match:
        return next(m for m in re.finditer(r'(?i)\b(?:in|of)\b',text)
                    if m.start()==match.start('field'))
    return None


def build_source_frame(text, start, section):
    regions=[]
    match=LIST_HEAD.match(text)
    if match and text[match.end():].strip():
        regions.append(SourceRegion(start,start+match.end(),match.group(),'LIST_HEAD'))
    # Mark grammar only, never the following object or unknown sibling.
    cue=re.match(r'(?i)^\s*(?:hiểu biết(?:\s+cơ bản)?\s+(?:về|với)|thành thạo|proficient\s+(?:in|with))\s+',text)
    if cue:regions.append(SourceRegion(start,start+cue.end(),cue.group(),'REQUIREMENT_CUE'))
    tail=re.search(r'(?i)\b(?:là\s+(?:một\s+)?(?:lợi thế|điểm cộng)|is\s+(?:a plus|an advantage|preferred))\s*[.!]?\s*$',text)
    if tail:regions.append(SourceRegion(start+tail.start(),start+tail.end(),tail.group(),'PREFERENCE_SUFFIX'))
    # Contextual proof of an education qualifier needs a recognized MAJOR at
    # consumption time; a standalone word 'related' is never globally ignored.
    education=list(re.finditer(r'(?i)\bdegree\s+(?:in|of)\b',text))
    if education:
        field=re.search(r'(?i)\b(?:or\s+)?(?:a\s+)?(?:related|equivalent)\s+fields?\s*[.!]?\s*$',text)
        if field and not re.search(r'(?i)\b(?:experience|kinh nghiệm|knowledge|understanding|proficient|thành thạo|làm việc|worked|working)\b',text[education[-1].end():field.start()]):
            regions.append(SourceRegion(start+field.start(),start+field.end(),field.group(),'EDUCATION_QUALIFIER'))
    if re.search(r'(?i)\b(?:tốt nghiệp|bằng|chuyên ngành|ngành học)\b',text):
        field=re.search(r'(?i)\b(?:hoặc\s+)?(?:(?:các\s+)?(?:ngành|lĩnh vực)\s+)?liên quan(?:\s+khác)?[.!]?\s*$',text)
        if field and not re.search(r'(?i)\b(?:kinh nghiệm|làm việc)\b',text[text.casefold().find('ngành') if 'ngành' in text.casefold() else 0:field.start()]):
            regions.append(SourceRegion(start+field.start(),start+field.end(),field.group(),'EDUCATION_QUALIFIER'))
    from .constraints import DURATION
    for quantity in DURATION.finditer(text):
        regions.append(SourceRegion(start+quantity.start(),start+quantity.end(),quantity.group(),'QUANTITY'))
    return SourceFrame(start,start+len(text),section,tuple(regions))


def preferred_predicate(text):
    """A final preference qualifies one predicate, not preceding requirements.

    An ability predicate is not itself a mandatory modal. Reject independent
    predicates, explicit obligations and quantities before interpreting its tail.
    """
    head=re.match(r'(?i)^\s*(?:có\s+khả\s+năng|khả\s+năng|ability\s+to|able\s+to|'
                  r'thành\s+thạo|proficient\s+(?:in|with))\s+',text)
    tail=re.search(r'(?i)\s+(?:là\s+(?:một\s+)?(?:lợi\s+thế|điểm\s+cộng)|'
                   r'is\s+(?:a\s+plus|an\s+advantage)|is\s+preferred)\s*[.!]?\s*$',text)
    if tail:
        from .section_recovery import explicit_experience_threshold
        from .constraints import duration_matches
        # An isolated preferred experience claim keeps its numeric bound.
        # Lists, independent clauses and mandatory predicates need their own
        # scope analysis; a trailing plus must not weaken those neighbors.
        if (explicit_experience_threshold(text) and len(duration_matches(text)) == 1
                and not re.search(r'(?i)[,;()\n]|\b(?:and|or|và|hoặc|hay|must|required|mandatory|phải|bắt buộc|yêu cầu)\b',text[:tail.start()])):
            return True
    if not head or not tail or tail.start()<=head.end():return False
    body=text[head.end():tail.start()]
    from .constraints import duration_matches
    return not (duration_matches(body) or re.search(
        r'(?i)[;\n]|\b(?:must|required|mandatory|bắt buộc|yêu cầu|tối thiểu|ít nhất)\b|'
        r'(?:,|\b(?:and|và))\s*(?:có\s+(?:khả năng|kinh nghiệm|kiến thức)|thành thạo|ability to|proficient)\b',body))


def overall_skill_with_role_scope(text, durations, bindings, mentions, offset):
    """One overall duration followed by an explicitly unquantified role scope.

    The number stays on the skill; 'of which experience as ...' introduces
    required roles without inventing a second numeric threshold.
    """
    if len(durations) != 1:return None
    skills=[m for m in mentions if m.id in bindings]
    roles=[m for m in mentions if m.entity_type=='ROLE']
    if len(skills)!=1 or not roles or len(skills)+len(roles)!=len(mentions):return None
    if any(not m.concept_id for m in mentions):return None
    first=min(m.evidence.start-offset for m in roles)
    bridge=text[skills[0].evidence.end-offset:first]
    if not re.fullmatch(r'(?i)\s*,\s*(?:trong đó\s+(?:có\s+)?kinh nghiệm(?:\s+thực tế)?\s+'
                        r'(?:(?:ở|tại|trong)\s+)?(?:vai trò|vị trí)|'
                        r'(?:including|of which)\s+(?:practical\s+)?experience\s+(?:as|in\s+(?:the\s+)?role))\s+',bridge):return None
    return {'policy':'OVERALL_SKILL_AND_UNQUANTIFIED_ROLE_SCOPE_V1',
            'skill_mention_id':skills[0].id,'role_mention_ids':[m.id for m in roles],
            'role_duration_inferred':False,'cv_evidence_verified':False}


def independent_skill_duration_proof(text, durations, bindings, mentions):
    """Prove source ownership, not CV duration or scoring eligibility.

    A shared number, alternative, extra entity or unbound quantity cannot pass.
    Existing binder remains responsible for identifying local grammatical links.
    """
    if len(durations)<2 or len(mentions)!=len(durations):
        return None
    if any(m.entity_type!='TECHNICAL_SKILL' for m in mentions):
        return None
    if re.search(r'(?i)\b(?:or|hoặc|hay|additional|subsequently|thêm|sau đó)\b',text):
        return None
    owners=[]
    for item in mentions:
        values=bindings.get(item.id,[])
        if len(values)!=1:return None
        owners.append((item.id,values[0].start(),values[0].end()))
    if len({a for _,a,_ in owners})!=len(durations):return None
    if {a for _,a,_ in owners}!={d.start() for d in durations}:return None
    return {'policy':'INDEPENDENT_SKILL_DURATION_BINDINGS_V1',
            'bindings':[{'mention_id':mid,'quantity_start':a,'quantity_end':b} for mid,a,b in owners],
            'cv_evidence_verified':False}


def _duration_unit(text,duration,owners,offset):
    end=max(m.evidence.end-offset for m in owners)
    # A grammatical suffix belongs to the local experience unit, not to the
    # conjunction leading to the next independently quantified requirement.
    suffix=re.match(r'(?i)\s+(?:experience|kinh nghiệm)\b',text[end:])
    if suffix:end+=suffix.end()
    return min(duration.start(),*(m.evidence.start-offset for m in owners)),max(duration.end(),end)


def _duration_scope_policy(text,units):
    units=sorted(units)
    if any(a[1]>b[0] for a,b in zip(units,units[1:])):return None
    gaps=[text[a[1]:b[0]] for a,b in zip(units,units[1:])]
    within=[bool(re.fullmatch(r'(?i)\s*,?\s*(?:trong đó|of which|including)\s+',gap)) for gap in gaps]
    if any(not nested and not re.fullmatch(r'(?i)\s*,?\s*(?:and|và)\s+',gap)
           for gap,nested in zip(gaps,within)):return None
    return 'WITHIN_INDEPENDENT_THRESHOLDS_V1' if any(within) else 'INDEPENDENT_TYPED_DURATION_BINDINGS_V1'


def independent_typed_duration_proof(text, durations, skill_bindings, role_bindings, mentions, offset):
    """Prove separate conjunctive role/skill scopes; never prove CV tenure.

    Reuse the binder's ownership, but require a bijection and an explicit
    conjunction between complete source units. Shared amounts, unrecognized
    roles, alternatives, subordinate scopes and extra objects retain review.
    """
    kinds={m.entity_type for m in mentions}
    if kinds!={'ROLE','TECHNICAL_SKILL'} or len(durations)<2 or len(mentions)!=len(durations):return None
    if any(not m.concept_id or m.normalization_method not in ('EXACT','ALIAS') for m in mentions):return None
    if re.search(r'(?i)\b(?:or|hoặc|hay|additional|subsequently|followed by|thêm|sau đó)\b',text):return None
    if len({duration_unit(d['unit']) for d in durations})!=1:return None
    owners=[];units=[]
    for mention in mentions:
        values=skill_bindings.get(mention.id,[]) if mention.entity_type=='TECHNICAL_SKILL' else [
            d for d in durations if len(role_bindings.get(d.start(),[]))==1
            and role_bindings[d.start()][0].id==mention.id]
        if len(values)!=1:return None
        d=values[0]
        owners.append({'mention_id':mention.id,'entity_type':mention.entity_type,
                       'quantity_start':d.start(),'quantity_end':d.end()})
        units.append(_duration_unit(text,d,[mention],offset))
    if {b['quantity_start'] for b in owners}!={d.start() for d in durations}:return None
    policy=_duration_scope_policy(text,units)
    if policy is None:return None
    proof={'policy':policy,
           'bindings':owners,'cv_evidence_verified':False}
    if policy=='WITHIN_INDEPENDENT_THRESHOLDS_V1':proof['same_employment_required']=False
    return proof


def role_choice_duration_proof(text,durations,skill_bindings,role_bindings,mentions,offset):
    """One amount may own a closed source-proven choice of known role titles."""
    if len(durations)<2 or {m.entity_type for m in mentions}!={'ROLE','TECHNICAL_SKILL'}:return None
    if any(not m.concept_id or m.normalization_method not in ('EXACT','ALIAS') for m in mentions):return None
    if len({duration_unit(d['unit']) for d in durations})!=1:return None
    if re.search(r'(?i)\b(?:similar|related|equivalent|tương đương|liên quan|additional|subsequently|followed by|thêm|sau đó)\b',text):return None
    units=[];groups=[];used=set();choices=0
    for d in durations:
        roles=sorted(role_bindings.get(d.start(),[]),key=lambda m:m.evidence.start)
        skills=[m for m in mentions if m.entity_type=='TECHNICAL_SKILL' and d in skill_bindings.get(m.id,[])]
        if roles and skills or not roles and len(skills)!=1:return None
        owners=roles or skills
        if len(roles)>1:
            if any(not re.fullmatch(r'(?i)\s*(?:/|or|hoặc|hay)\s*',text[a.evidence.end-offset:b.evidence.start-offset])
                   for a,b in zip(roles,roles[1:])):return None
            choices+=1
        ids={m.id for m in owners}
        if used&ids:return None
        used.update(ids);units.append(_duration_unit(text,d,owners,offset))
        groups.append({'mention_ids':[m.id for m in owners],'entity_type':owners[0].entity_type.value,
                       'relation':'ANY_OF' if len(owners)>1 else 'ATOM',
                       'quantity_start':d.start(),'quantity_end':d.end()})
    if not choices or used!={m.id for m in mentions}:return None
    policy=_duration_scope_policy(text,units)
    if policy is None:return None
    proof={'policy':policy,'bindings':groups,'cv_evidence_verified':False,'role_choice_bindings':True}
    if policy=='WITHIN_INDEPENDENT_THRESHOLDS_V1':proof['same_employment_required']=False
    return proof


def refine_source_frame(frame,text,mentions):
    from app.services.source_criteria import owned_modifiers
    from dataclasses import replace
    owners=[(m.evidence.start-frame.start,m.evidence.end-frame.start,m.entity_type,m.id)
            for m in mentions if m.concept_id]
    regions=[*frame.regions,*[SourceRegion(frame.start+a,frame.start+b,text[a:b],'OWNED_QUALIFIER',owner)
            for a,b,owner in owned_modifiers(text,owners)]]
    from app.services.source_names import names,POLICY as LITERAL_POLICY
    for ref in names(text):
        owners=[m for m in mentions if (m.evidence.start,m.evidence.end)==(frame.start+ref.start,frame.start+ref.end) and m.detection_metadata.get('source_literal_policy')==LITERAL_POLICY]
        for owner in owners:regions.append(SourceRegion(owner.evidence.start,owner.evidence.end,owner.surface,'SOURCE_NAMED_OBJECT',owner.id))
    from app.services.source_names import HEAD
    for head in HEAD.finditer(text):
        owners=[m for m in mentions if m.detection_metadata.get('source_literal_policy')==LITERAL_POLICY and m.evidence.start>=frame.start+head.end() and not HEAD.search(text,head.end(),m.evidence.start-frame.start)]
        if owners:regions.append(SourceRegion(frame.start+head.start(),frame.start+head.end(),head.group(),'TYPED_OBJECT_HEAD',owners[0].id))
    return replace(frame,regions=tuple(regions))

def homogeneous_duration_graph(text,durations,skill_bindings,role_bindings,mentions,offset):
    """Prove a closed skill-only list or explicitly quantified peer alternatives."""
    if not durations or len(mentions)<2 or any(role_bindings.values()):return None
    if any(m.entity_type!='TECHNICAL_SKILL' or not m.concept_id or m.normalization_method not in ('EXACT','ALIAS') for m in mentions):return None
    ordered=sorted(mentions,key=lambda m:m.evidence.start)
    if any(len(skill_bindings.get(m.id,[]))!=1 for m in ordered):return None
    used={skill_bindings[m.id][0].start() for m in ordered}
    if used!={d.start() for d in durations}:return None
    if re.search(r'(?i)\b(?:additional|subsequently|followed by|thêm|sau đó|of which|trong đó)\b',text):return None
    if len(durations)==1:
        gaps=[text[a.evidence.end-offset:b.evidence.start-offset] for a,b in zip(ordered,ordered[1:])]
    elif len(durations)==len(ordered):
        units=sorted(_duration_unit(text,skill_bindings[m.id][0],[m],offset) for m in ordered)
        if any(a[1]>b[0] for a,b in zip(units,units[1:])):return None
        gaps=[text[a[1]:b[0]] for a,b in zip(units,units[1:])]
    else:return None
    operators=[]
    for gap in gaps:
        m=re.fullmatch(r'(?i)\s*,?\s*(and|or|và|hoặc|hay|/|,|&)\s*',gap)
        if not m:return None
        operators.append('OR' if m[1].casefold() in ('or','hoặc','hay','/') else 'AND' if m[1]!=',' else 'COMMA')
    explicit=set(operators)-{'COMMA'}
    if len(explicit)>1:return None
    return {'policy':'HOMOGENEOUS_SKILL_DURATION_GRAPH_V1','operator':next(iter(explicit),'AND'),
            'bindings':[{'mention_id':m.id,'quantity_start':skill_bindings[m.id][0].start(),
                         'quantity_end':skill_bindings[m.id][0].end()} for m in ordered],
            'cv_evidence_verified':False}

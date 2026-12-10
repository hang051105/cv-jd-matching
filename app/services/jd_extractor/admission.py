"""Admission is separate from discovery: unknown text is not a technical type.

Source-owned predicates and explicit typed contexts retain their existing type.
Untyped heuristic proposals need named-identifier evidence; otherwise preserve
them in source review, without inventing a typed scoring entity.
"""
import re

UNTYPED_REASONS={'SOURCE_STRUCTURE','KNOWN_LIST','UNKNOWN_CUE','FALLBACK','TYPED_SECTION','COUNTED_FIELD_HEAD'}
GRAMMAR=re.compile(r'(?i)^(?:có|và|hoặc|hay|liên quan|tương đương|related|equivalent|and|or|of|in|là\s+(?:một\s+)?(?:lợi thế|điểm cộng)|is\s+(?:a plus|an advantage|preferred))$')
GENERIC_HEAD=re.compile(r'(?i)^(?:(?:các|những|other|related|một số|các loại)\s+)?(?:ngôn ngữ(?: lập trình)?|programming languages?|thư viện|libraries|library|frameworks?|công cụ|tools?|phần mềm|công nghệ|technologies|technology|phương pháp|hệ thống|kỹ thuật)(?:\s+(?:liên quan|khác|tương tự|related|other))*$')

def jd_alias_context_safe(text,start,end,kind):
    """Disambiguate the reviewed product/profession alias in JD context only.

    CV skills sections have their own typing context and must not inherit JD
    applicant-intent restrictions from the shared skill surface policy.
    """
    from app.services.skill_candidate_policy import product_alias_context_is_safe
    return product_alias_context_is_safe(text,start,end,kind,'Adobe Illustrator')

def proposal_explanation(proposal,mentions,frame=None,noncriterion_ranges=()):
    """Overlap alone is not coverage: keep any unexplained argument for review."""
    from .cues import LEAD_IN
    from .open_world import ACTION_HEAD
    chars=list(proposal['surface']);covered=[]
    source_explained=False
    for left,right in noncriterion_ranges:
        a=max(proposal['start'],left);b=min(proposal['end'],right)
        if a<b:
            chars[a-proposal['start']:b-proposal['start']]=[' ']*(b-a)
            source_explained=True
    for mention in mentions:
        a=max(proposal['start'],mention.evidence.start);b=min(proposal['end'],mention.evidence.end)
        from app.services.source_criteria import whole_predicate
        source_predicate=(getattr(mention,'entity_type',None)=='CAPABILITY' and whole_predicate(mention.surface) is not None)
        source_named=frame is not None and any(r.role=='SOURCE_NAMED_OBJECT' and r.owner_id==mention.id for r in frame.regions)
        if (mention.concept_id or source_predicate or source_named) and a<b:
            covered.append(mention.id);chars[a-proposal['start']:b-proposal['start']]=[' ']*(b-a)
    # A typed qualifier belongs to the preceding resolved major. It can be a
    # separate proposal without overlapping that major, but cannot explain an
    # arbitrary unrecognized field or a later independent requirement.
    if frame is not None:
        for region in frame.regions:
            if region.role=='OWNED_QUALIFIER' and any(m.id==region.owner_id and m.concept_id for m in mentions):
                a=max(proposal['start'],region.start);b=min(proposal['end'],region.end)
                if a<b:
                    chars[a-proposal['start']:b-proposal['start']]=[' ']*(b-a);source_explained=True
            if region.role!='EDUCATION_QUALIFIER':continue
            owners=[m for m in mentions if getattr(m,'entity_type',None)=='MAJOR' and m.concept_id
                    and frame.start<=m.evidence.start<m.evidence.end<=region.start]
            a=max(proposal['start'],region.start);b=min(proposal['end'],region.end)
            if owners and a<b:
                chars[a-proposal['start']:b-proposal['start']]=[' ']*(b-a)
                source_explained=True
    # A source-derived head explains grammar, never an unknown sibling. Require
    # recognized evidence in this proposal before using the structural proof.
    if covered and frame is not None:
        for region in frame.regions:
            a=max(proposal['start'],region.start);b=min(proposal['end'],region.end)
            if a<b:chars[a-proposal['start']:b-proposal['start']]=[' ']*(b-a)
    residual=LEAD_IN.sub('',''.join(chars).strip(' ,;:.()…')).strip(' ,;:.()…')
    # A generic work-object head qualifies the named technology already kept
    # by the technical-object policy. It cannot explain an unknown domain,
    # another action, or a proposal with no recognized technical argument.
    action = ACTION_HEAD.match(residual)
    generic_work_object = bool(action and re.fullmatch(
        r'(?i)\s+(?:(?:các|những|the)\s+)?(?:sản phẩm|ứng dụng|hệ thống|phần mềm|products?|applications?|services?|systems?|software)\s*',
        residual[action.end():]) and covered and all(
        m.entity_type == 'TECHNICAL_SKILL' for m in mentions if m.id in covered))
    # A source count/class head is grammar only when all its named members are
    # recognized and the existing expression parser can represent that count.
    # Removing the labels must leave just the count and class, no unknown peer.
    counted = re.sub(r'[(),.…]', ' ', residual)
    counted = ' '.join(counted.split())
    counted_head = bool(covered and re.fullmatch(
        r'(?i)(?:(?:at least|minimum(?: of)?|tối thiểu|ít nhất)\s+)?(?:1|one|một)\s+'
        r'(?:(?:front[ -]?end|back[ -]?end)\s+)?(?:frameworks?|languages?|ngôn ngữ(?: lập trình)?)'
        r'(?:\s+(?:front[ -]?end|back[ -]?end))?', counted))
    explained=bool(covered or source_explained) and (not residual or bool(ACTION_HEAD.fullmatch(residual)
        or GRAMMAR.fullmatch(residual) or GENERIC_HEAD.fullmatch(residual) or generic_work_object or counted_head))
    return covered,residual,explained


def applicant_predicate_boundary(surface):
    for match in re.finditer(
            r'(?<!\w)(?:Có\s+(?:khả năng|kinh nghiệm|kiến thức|hiểu biết)|Thành\s+thạo|Tốt\s+nghiệp|'
            r'Ability\s+to|Experience\s+with|Knowledge\s+of)\b',surface):
        if surface[:match.start()].count('(')==surface[:match.start()].count(')'):
            return match.start()
    return None

def admission(candidate,text, *, known_technical_ranges=()):
    """Return (accepted, reason), keeping unresolved proposals auditable."""
    surface=text[candidate.start:candidate.end].strip()
    if candidate.concept:return True,'RESOLVED_CONCEPT'
    # Predicates are not new product names, regardless of which discovery
    # heuristic proposed them. Reviewed identifiers still resolve above.
    from app.services.source_actions import ACTION
    from .open_world import ACTION_HEAD
    if candidate.kind in (None, 'TECHNICAL_SKILL'):
        head = ACTION.match(surface) or ACTION_HEAD.match(surface)
        if head and any(a <= candidate.start and candidate.start+head.end() <= b <= candidate.end
                        for a,b in known_technical_ranges):
            # A resolved compound may itself start with a verb (Data Processing).
            # Its head is already typed; a technology occurring only after an
            # unseen action does not supply this ownership proof.
            return True,'RESOLVED_TECHNICAL_HEAD'
        if head and head.end() < len(surface):
            from .constraints import duration_matches
            # An explicitly quantified experience object may be an activity,
            # not a product. Keep the whole activity for the duration binder;
            # never accept a bare verb or borrow an unrelated earlier number.
            for quantity in duration_matches(text):
                if quantity.end() <= candidate.start and re.fullmatch(
                        r'(?i)\s*(?:(?:of\s+)?(?:professional\s+)?(?:work(?:ing)?\s+)?experience'
                        r'(?:\s+working)?(?:\s+(?:in|with|using|of|on))?|kinh nghiệm'
                        r'(?:\s+làm việc)?(?:\s+(?:với|về|trong|trên))?)\s*',
                        text[quantity.end():candidate.start]):
                    return True,'QUANTIFIED_TECHNICAL_ACTIVITY'
        if head and (head.end() == len(surface) or
                     candidate.reason in UNTYPED_REASONS and surface[head.end()].isspace()):
            return False,'ACTION_NOT_IDENTIFIER'
    if candidate.kind=='TECHNICAL_SKILL' and applicant_predicate_boundary(surface) is not None:
        return False,'CROSSES_APPLICANT_PREDICATE'
    if GRAMMAR.fullmatch(surface):return False,'GRAMMATICAL_FRAGMENT'
    if candidate.kind not in (None,'TECHNICAL_SKILL') or candidate.reason not in UNTYPED_REASONS:
        return True,'EXPLICIT_TYPE_OR_SOURCE_OWNER'
    if GENERIC_HEAD.fullmatch(surface):return False,'GENERIC_LIST_HEAD'
    # A name-shaped identifier is evidence of a named object, not proof of a
    # taxonomy concept. Keep it unresolved, with the original source context.
    if re.fullmatch(r'[A-Za-z][A-Za-z0-9.+#/_-]*',surface):
        return True,'SOURCE_IDENTIFIER'
    # Capitalized multiword labels can be genuine new technologies. Narrative
    # phrases remain proposals rather than being assigned TECHNICAL_SKILL.
    words=surface.split()
    if words and len(words)<=6 and all(re.fullmatch(r'[A-Z][A-Za-z0-9.+#/_-]*',w) for w in words):
        return True,'SOURCE_NAMED_LABEL'
    # Explicit professional/technique scopes establish a technical requirement
    # context for unseen work objects or named techniques. Keep the existing
    # broad technical category without inventing a taxonomy concept.
    prefix=text[:candidate.start]
    if re.search(r'(?i)(?:kinh nghiệm|experience|kỹ thuật|techniques?|kiểm thử|testing|thiết bị|devices?)\b[^.!?;]{0,120}$',prefix):
        return True,'PROFESSIONAL_CAPABILITY_CONTEXT'
    # 23/11/2026: a member of a 'Parent: a, b, c' enumeration is typed by its
    # parent, like its single-word siblings ('window functions', 'vòng lặp').
    from app.services.source_candidates import colon_enumeration
    colon=colon_enumeration(text)
    if (colon is not None and colon<=candidate.start and len(words)<=4 and not re.search(r'[.!?]',text[colon:candidate.start])
            and any(b<colon for a,b in known_technical_ranges)
            and not re.search(r'(?i)\blà gì\b|^(?:tại sao|vì sao|như thế nào|why|how)\b',surface)):
        return True,'COLON_LIST_MEMBER'
    return False,'UNCLASSIFIED_SOURCE_PROPOSAL'

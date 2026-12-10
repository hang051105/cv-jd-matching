"""Language-independent source boundaries, never a term-to-concept dictionary."""
import re
import unicodedata
from dataclasses import dataclass

@dataclass(frozen=True)
class SourceCandidate:
    start:int
    end:int
    kind:str='TECHNICAL_SKILL'

# These describe syntax/lead-ins, not the vocabulary of an IT specialization.
LEAD=re.compile(r'(?i)^\s*(?:(?:có\s+)?(?:kiến thức|hiểu biết|kinh nghiệm|kỹ năng|kĩ năng)|nắm vững|thành thạo|am hiểu|biết(?: dùng| sử dụng)?|sử dụng|knowledge|experience|familiarity|proficien(?:cy|t)|understanding)(?:\s+(?:cơ bản|tốt|về|với|trong|of|with|in))?\s*[:：]?\s*')
# Try each whitespace run once, rather than restarting a greedy scan at every
# space when no separator or purpose tail follows. Original offsets stay intact.
SEP=re.compile(r'(?:(?<!\s)\s*|(?<=\s))(?:[,;/]|\b(?:và|hoặc|hay|and|or)\b)\s*',re.I)
TAIL=re.compile(r'(?<!\s)\s+(?:(?:hoặc\s+)(?:ngành\s+)?(?:liên quan|tương đương)\b|(?:or\s+)?(?:related|equivalent)\b|(?:khi|để|nhằm|to ensure|in order to|is a plus|là lợi thế|là gì)\b)',re.I)
# 23/11/2026: 'Parent: a, b, c' enumerates the parent's content. The member list
# starts after the colon; a proficiency lead-in of the first member is syntax.
MEMBER_LEAD=re.compile(r"(?i)(?:(?:you(?:'re|\s+are)\s+)?(?:(?:very|highly)\s+)?(?:confident|comfortable|familiar|experienced|proficient|skilled)\s+(?:with|in|using)"
                       r"|including|such as|bao gồm|gồm)\s+")
QUESTION_ITEM=re.compile(r'(?i)(?:tại sao|vì sao|như thế nào|why|how)\b')

FIELD_LABEL=re.compile(r'(?i)\s*(?:location|address|địa điểm|địa chỉ|nơi làm việc|note|lưu ý|benefits?|perks|salary|'
                       r'lương|mức lương|thu nhập|time|thời gian|working hours?|contact|liên hệ|e-?mail|phone|website|'
                       r'hình thức|quyền lợi|chế độ|phúc lợi|vị trí|position|title|department|phòng ban|level|cấp bậc)\b')


FIELD_TAIL=re.compile(FIELD_LABEL.pattern.replace(r'(?i)\s*', r'(?i)\b', 1)+r'\s*$')


def field_head(head):
    """An information field label starts or ends the head ('Experience level')."""
    return bool(FIELD_LABEL.match(head) or FIELD_TAIL.search(head))


def colon_enumeration(text):
    """Offset after the colon of a short 'Parent: a, b, c' head, else None.

    The head is a short phrase (no sentence end, not an information field
    label) and at least one top-level list separator follows the colon.
    """
    for colon in re.finditer(r'[:：]',text):
        head=text[:colon.start()]
        if not head.strip() or len(head.split())>8 or re.search(r'[.;!?\n]',head) or field_head(head):
            continue
        # The parent is a named object: an acronym, a mixed-case or symbol-bearing
        # name, or a capitalised word that does not merely start the sentence.
        words=head.split()
        named=any(re.fullmatch(r'\(?[A-Z][A-Z0-9.+#]{1,9}\)?',w) or re.search(r'[a-z][A-Z]|[A-Za-z][+#]',w)
                  or index>0 and re.fullmatch(r'[A-Z][A-Za-z0-9.+#-]+',w) for index,w in enumerate(words))
        if not named:
            continue
        if any(m.group().strip() in (',',';') for m in top_level_separators(text,colon.end(),len(text))):
            return colon.end()
    return None


GRAMMATICAL_ITEMS=frozenset('a an the all one more some any both either other he she it we you they if as be is are was were not new this that than also or and'.split())

def top_level_separators(text,start,end):
    """Separators inside balanced parentheses belong to their local list.

    Unbalanced input deliberately keeps its former conservative discovery path;
    this helper does not repair source punctuation or infer logical relations.
    """
    stack=[];groups=[]
    for pos in range(start,end):
        if text[pos]=='(':stack.append(pos)
        elif text[pos]==')':
            if not stack:return list(SEP.finditer(text,start,end))
            left=stack.pop();groups.append((left,pos))
    if stack:return list(SEP.finditer(text,start,end))
    return [m for m in SEP.finditer(text,start,end)
            if not any(a<m.start()<b for a,b in groups)]

def candidates(text,*,skill_section=False):
    """Extract compact list members using explicit syntax, preserving offsets.

    A colon introduces a typed list; a cue introduces knowledge/tool objects.
    Ordinary narrative prose is deliberately not tokenized into arbitrary nouns.
    """
    regions=[]
    leading_regions=set()
    for colon in re.finditer(r'[:：]',text):
        prefix=text[:colon.start()]
        if re.search(r'kỹ thuật|phương pháp|kỹ năng|kĩ năng|công nghệ|công cụ|skills?|techniques?|methods?|tools?|technologies',prefix,re.I):
            regions.append((colon.end(),len(text)))
    lead=LEAD.match(text)
    if lead:
        regions.append((lead.end(),len(text)))
        # A named object followed by a purpose clause keeps its identifier.
        body=text[lead.end():]
        name=re.match(r'[A-Z][\w.+#-]*(?:\s+[A-Z][\w.+#-]*)*',body)
        if name and re.search(r'\b(?:để|nhằm|to|for)\b',body):
            regions.append((lead.end(),lead.end()+name.end()))
    # Named experience after a leading quantity still owns that quantity.
    # Otherwise an unknown "site construction" object disappears and any
    # unrelated career years can incorrectly satisfy the resulting atom.
    from app.services.jd_extractor.constraints import duration_matches
    for quantity in duration_matches(text):
        prefix=re.match(r'(?i)\s*(?:(?:of\s+)?(?:professional\s+)?(?:work(?:ing)?\s+)?experience(?:\s+working)?(?:\s+(?:in|with|using|as|of|on))?|kinh nghiệm(?:\s+làm việc)?(?:\s+(?:với|về|trong|trên))?)\b\s*',text[quantity.end():])
        if prefix:
            region=(quantity.end()+prefix.end(),len(text))
            regions.append(region);leading_regions.add(region)
    # Object lists in a qualified source sentence, e.g. "on A, B and C".
    for m in re.finditer(r'\b(?:trên|on)\s+',text,re.I):
        if SEP.search(text,m.end()):regions.append((m.end(),len(text)))
    if skill_section:regions.append((0,len(text)))
    colon=colon_enumeration(text)
    if colon is not None:
        regions.append((colon,len(text)))
    def after_colon(start,end):
        colon=re.compile(r'[:：]').search(text,start,end)
        if colon and text[start:colon.start()].strip() and len(text[start:colon.start()].split())<=6:
            # 'Experience level: Mid-Level' is a field value, not a member list.
            return end if field_head(text[:colon.start()]) else colon.end()
        return start
    regions=[(after_colon(a,b),b) for a,b in regions]
    # Keep local members discoverable as well as their attached parent. This
    # preserves unseen examples without flattening them into outer siblings.
    stack=[];nested=[]
    for pos,char in enumerate(text):
        if char=='(':stack.append(pos)
        elif char==')' and stack:
            left=stack.pop()
            if SEP.search(text,left+1,pos):nested.append((left+1,pos))
    for a,b in nested:
        if any(start<=a<b<=end for start,end in regions):regions.append((a,b))
    # Shared-head coordination: the trailing modifiers in "... X or Y".
    # Detect boundaries, without mapping X/Y to any predetermined concept.
    for m in re.finditer(r'(?P<left>[\w.+#-]+)\s+(?:hoặc|or)\s+(?P<right>[\w.+#-]+)',text,re.I):
        def identifier(value):
            return value.casefold() not in GRAMMATICAL_ITEMS and len(value)>1 and (value[:1].isupper() or bool(re.search(r'[.+#\d]',value)))
        typed_context=bool(re.search(r'(?i)\b(?:kiểm thử|testing|platform|nền tảng|ứng dụng|applications?|technolog\w*|công nghệ)\b',text[max(0,m.start()-100):m.start()]))
        if m['left'].isascii() and m['right'].isascii() and (regions or skill_section or typed_context or identifier(m['left']) and identifier(m['right'])):
            regions.extend([m.span('left'),m.span('right')])
    out={}
    for start,end in regions:
        separators=[m for m in top_level_separators(text,start,end) if not (m.group().strip()=='/' and re.search(r'(?i)sản phẩm\s*$',text[:m.start()]))
                    # 'đọc/ghi file': two short lowercase verbs sharing one object.
                    and not (m.group()=='/' and re.search(r'(?:^|[\s,(])[^\W\d_A-Z]{1,6}$',text[:m.start()])
                             and re.match(r'[^\W\d_A-Z]{1,6}\s+\w',text[m.end():]) and text[:m.start()][-1:].islower())]
        cuts=[start,*[m.end() for m in separators]]
        stops=[*[m.start() for m in separators],end]
        for a,b in zip(cuts,stops):
            while a<b and text[a] in ' \t-•*(':a+=1
            while b>a and (text[b-1] in ' .:' or
                    text[b-1]==')' and text[a:b].count(')')>text[a:b].count('(')):b-=1
            lead_in=MEMBER_LEAD.match(text,a,b)
            if lead_in:a=lead_in.end()
            if QUESTION_ITEM.match(text,a,b):continue
            tail=TAIL.search(text[a:b])
            if tail:b=a+tail.start()
            # A trailing work duration constrains the named object; it is not
            # part of that object's surface. Keep a leading duration or a
            # meaningful trailing object intact rather than dropping scope.
            for quantity in duration_matches(text[a:b]):
                if quantity.start()>0 and re.fullmatch(r'(?i)\s*(?:(?:trở lên|trở xuống|hoặc hơn|or more|and above)\s*)?[.!]?\s*',text[a+quantity.end():b]):
                    b=a+quantity.start()
                    while b>a and text[b-1].isspace():b-=1
                    break
            v=text[a:b]
            # Reject overlong regions before matching whitespace-heavy numeric
            # tails. Compact named objects have already been trimmed above.
            if not v or len(v)>100 or len(v.split())>8 or not any(c.isalpha() for c in v):continue
            whole_quantities=duration_matches(v)
            if len(whole_quantities)==1 and whole_quantities[0].start()==0 and re.fullmatch(r'(?i)\s*(?:(?:trở lên|trở xuống|hoặc hơn|or more|and above)\s*)?[.!]?\s*',v[whole_quantities[0].end():]):continue
            if (start,end) in leading_regions and re.fullmatch(r'(?i)(?:is\s+)?(?:required|preferred|necessary|mandatory|optional|trở lên|trở xuống|hoặc hơn|là lợi thế|là yêu cầu|cần thiết)',v):continue
            if (start,end) in leading_regions and re.fullmatch(r'(?i)(?:ưu tiên\s+)?(?:đọc hiểu|nghe|nói|đọc|viết)(?:\s+(?:tốt|thành thạo))?',v):continue
            if (start,end) in leading_regions and (re.fullmatch(r'(?i)(?:quản lý|management)',v)
                    or re.fullmatch(r'(?i)(?:(?:ở|tại)\s+)?(?:vị trí|vai trò)\s+(?:ứng tuyển|tuyển dụng|này)',v)):continue
            if v.casefold() in GRAMMATICAL_ITEMS:continue
            if re.search(r'\b(?:đã|sẽ|phải|giúp|đạt|we|you|will|must)\b',v,re.I):continue
            from app.services.semantic.guards import meaningful
            if re.fullmatch(r'(?i)(?:các?\s+)?(?:công cụ|phương pháp|ngành)\s+(?:tương tự|liên quan)',v):continue
            if meaningful(v):out[a,b]=SourceCandidate(a,b)
    return list(out.values())

def acronym_matches(surface,canonical):
    """Derive initials from approved labels instead of enumerating abbreviations."""
    from .taxonomy_acronyms import initials_match, parenthetical_acronym
    if parenthetical_acronym(canonical):
        canonical = canonical.rsplit('(', 1)[0].strip()
    return initials_match(surface, canonical)

"""Approved local preference policy; never rewrite source text or infer aliases."""
import re
POLICY='PARENTHETICAL_ADVANTAGE_IS_SEPARATE_PREFERENCE_V1'
HEAD=re.compile(r'(?i)^\s*(?:thành thạo|thông thạo|proficient(?:\s+(?:in|with))?|knowledge of|có kiến thức(?: tốt)? về|có kinh nghiệm(?: làm việc)? với)\s+\S')
INNER=re.compile(r'(?is)^\s*(?:(?:hoặc|or)\s+)?(?P<body>\S.*?\s+(?:là\s+(?:một\s+)?(?:lợi thế|điểm cộng)|is\s+(?:a plus|an advantage|preferred)))\s*$')


def split_preference(text):
    """Return source ranges for an outer requirement and its local preference.

    Only an independently named advantage in a final balanced parenthesis is
    split. A bare OR, whole-predicate qualifier, nested scope or trailing new
    requirement retains its existing parser path.
    """
    if not HEAD.match(text):return []
    groups=list(re.finditer(r'\([^()]*\)',text))
    if len(groups)!=1 or text.count('(')!=1 or text.count(')')!=1:return []
    group=groups[0]
    if text[group.end():].strip(' \t\r\n.!?'):return []
    inner=INNER.fullmatch(text[group.start()+1:group.end()-1])
    if not inner:return []
    left=len(text[:group.start()].rstrip(' ,;'))
    if not HEAD.match(text[:left]):return []
    a=group.start()+1+inner.start('body');b=group.start()+1+inner.end('body')
    return [(0,left,False),(a,b,True)]


def owned_preferred_identifier(source,start,end):
    """Recover a compact name from this policy's source-proven preferred part.

    This preserves a new named object; it does not create a taxonomy mapping.
    Known names of any entity type keep their normal recognition path.
    """
    left=source.rfind('\n',0,start)+1
    right=source.find('\n',end)
    if right<0:right=len(source)
    line=source[left:right]
    offset=len(line)-len(line.lstrip(' \t-*+•'))
    parts=split_preference(line[offset:])
    if not any(preferred and left+offset+a==start and left+offset+b==end for a,b,preferred in parts):return None
    value=source[start:end]
    tail=re.search(r'(?i)\s+(?:là\s+(?:một\s+)?(?:lợi thế|điểm cộng)|is\s+(?:a plus|an advantage|preferred))\s*$',value)
    if not tail:return None
    name=value[:tail.start()].rstrip()
    if re.fullmatch(r'[A-Z][A-Za-z0-9.+#/_-]*(?:\s+[A-Z][A-Za-z0-9.+#/_-]*){0,5}',name):
        return 0,len(name)
    return None


# Explicit repeated applicant predicates supply local source boundaries. This
# pass is deliberately narrower than sentence recovery: every preference must
# have a proven end before any requiredness is reassigned.
LOCAL_HEAD = re.compile(
    r"(?<!\w)(?:Có\s+(?i:kinh nghiệm|kiến thức|hiểu biết|khả năng|kỹ năng|kĩ năng|tư duy|tiếng)\b"
    r"|Thành\s+thạo\b|Kỹ\s+năng\b|Am\s+hiểu\b|Tốt\s+nghiệp\b|Cẩn\s+thận\b|Chủ\s+động\b"
    r"|Ưu\s+tiên(?:\s+(?i:ứng viên))?\b"
    r"|Experience\s+(?i:with|in)\b|Knowledge\s+(?i:of)\b|Proficient\s+(?i:in|with)\b)"
)
LOCAL_SUFFIX = re.compile(
    r'(?i)\b(?:là\s+(?:một\s+)?(?:lợi thế|điểm cộng)|is\s+(?:a plus|an advantage|preferred))\b'
)


def local_preference_parts(text):
    if re.match(r'(?i)^\s*(?:nếu|khi|không|chưa|if|unless|not|one of|một trong)\b', text):return []
    depth=0;quote=None;outside=set()
    for i,ch in enumerate(text):
        if quote:
            if ch==quote:quote=None
            continue
        if ch in ('"','“'):quote='”' if ch=='“' else ch;continue
        if ch in '([{':depth+=1
        elif ch in ')]}':depth=max(0,depth-1)
        elif depth==0:outside.add(i)
    heads=[]
    for m in LOCAL_HEAD.finditer(text):
        if m.start() not in outside or m.start() and not text[m.start()-1].isspace():continue
        prefix=text[:m.start()].rstrip(' ,')
        if re.search(r'(?i)(?:\b(?:và|hoặc|hay|and|or|như|including|if|nếu)|[:/])$',prefix):continue
        heads.append(m)
    if len(heads)<2:return []
    suffixes=[m for m in LOCAL_SUFFIX.finditer(text) if m.start() in outside]
    prefixes=[m for m in heads if m.group().startswith('Ưu tiên')]
    if not suffixes and not prefixes:return []
    # A leading preference can own subsequent technology predicates. Only a
    # new education obligation proves an independent reset in that case.
    if prefixes and prefixes[0].start()==len(text)-len(text.lstrip()):
        degree=next((m for m in heads if m.group().startswith('Tốt nghiệp')),None)
        if degree is None:return []
        return [(0,degree.start(),True),(degree.start(),len(text),False)]
    for suffix in suffixes:
        tail=text[suffix.end():]
        if tail.strip(' \t\r\n.,;!?') and not any(
            not text[suffix.end():h.start()].strip(' \t\r\n.,;!?') for h in heads if h.start()>=suffix.end()
        ):return []
    # An internal prefix without its own end remains unresolved. Do not use a
    # later known skill to guess the scope of an intervening preferred field.
    if prefixes:return []
    starts=sorted({0,*[m.start() for m in heads],len(text)})
    parts=[]
    for a,b in zip(starts,starts[1:]):
        while a<b and text[a] in ' ,':a+=1
        if a==b:continue
        body=text[a:b].rstrip(' \t\r\n.,;!?')
        preferred=bool(LOCAL_SUFFIX.search(body) and LOCAL_SUFFIX.search(body).end()==len(body))
        parts.append((a,b,preferred))
    return parts if len(parts)>1 else []

"""Lexical choice scope shared by segmentation and expression extraction."""
import re

from app.services.illustrative_scope import ONE_OF, EXAMPLE_INTRO, illustrative_relation


def counted_source_members(text,protected_ranges=()):
    """Recover outer members of an explicit quantified colon list.

    Return source scopes only. No assertion is made that an unmarked attachment
    is an example, an alternative or an additional mandatory requirement.
    """
    count=re.search(r'(?i)\b(?:at least|minimum(?: of)?|ít nhất|tối thiểu)\s+'
                    r'(?P<n>[2-9]|two|three|four|five|hai|ba|bốn|năm)\s+(?:of|trong)\b',text)
    if not count:return None
    colon=text.find(':',count.end())
    if colon<0 or '(' in text[count.end():colon]:return None
    body=text[colon+1:]
    depth=0
    for char in body:
        if char=='(':depth+=1
        elif char==')':
            depth-=1
            if depth<0:return None
    if depth or ';' in body or '\n' in body:return None
    from app.services.source_candidates import top_level_separators
    separators=[m for m in top_level_separators(text,colon+1,len(text)) if m.group().strip()!='/'
                and not any(a<m.start()<b for a,b in protected_ranges)]
    members=[]
    for a,b in zip([colon+1,*[m.end() for m in separators]],
                   [*[m.start() for m in separators],len(text)]):
        a+=len(text[a:b])-len(text[a:b].lstrip())
        b=a+len(text[a:b].rstrip(' .'))
        if a<b:members.append((a,b))
    if len(members)<2:return None
    word=count['n'].casefold()
    amount=int(word) if word.isdigit() else dict(two=2,three=3,four=4,five=5,hai=2,ba=3,bốn=4,năm=5)[word]
    return amount,members


def counted_field_examples(text,mentions,origin=0):
    """Optional examples stay visible even when their concept is unresolved."""
    counted=counted_source_members(text,[(m.evidence.start-origin,m.evidence.end-origin)
                                        for m in mentions if m.concept_id])
    if not counted:return []
    from .constraints import duration_matches
    out=[]
    for left,right in counted[1]:
        opening=text.find('(',left,right);closing=text.rfind(')',left,right)
        if opening<0 or closing<=opening or text[closing+1:right].strip():continue
        body=text[opening+1:closing]
        if duration_matches(body) or re.search(r'(?i)[<>=]|\b(?:not|without|must|required|không|bắt buộc)\b',body):continue
        heads=[m.id for m in mentions if m.entity_type=='TECHNICAL_SKILL'
               and origin+left<=m.evidence.start and m.evidence.end<=origin+opening]
        if not heads:continue
        arguments=[m.id for m in mentions if m.entity_type=='TECHNICAL_SKILL'
                   and origin+opening<m.evidence.start and m.evidence.end<=origin+closing]
        out.append({'type':'COUNTED_FIELD_EXAMPLES','owner_ids':heads,'argument_ids':arguments,
                    'start':origin+opening+1,'end':origin+closing,'text':body,
                    'unknown_examples_are_independent_requirements':False})
    return out


def example_choice_context(text, ranges):
    """Return the context between an explicit choice cue and its example list.

    Preserve the context mention for audit; it is not a peer alternative. Only
    identify a list scope when at least two extracted alternatives follow it.
    """
    cue = ONE_OF.search(text)
    intro = EXAMPLE_INTRO.search(text, cue.end()) if cue else None
    if intro and sum(a >= intro.end() for a, _ in ranges) >= 2:
        return cue.end(), intro.start()
    return None


# Grammatical scaffolding between list members, never a vocabulary of skills.
CHOICE_BRIDGE = re.compile(
    r"\s*(?:/|,|\b(?:or|hoặc|hay)\b)\s*"
    r"(?:(?:các|những|nhóm|other|similar|an?|the)\s+)*"
    r"(?:(?:công cụ|công nghệ|nền tảng|hệ thống|ngành|lĩnh vực|"
    r"tools?|technolog(?:y|ies)|platforms?|systems?|frameworks?)\s+)*", re.I)
# 23/11/2026: 'Công nghệ thông tin, Kỹ thuật phần mềm hay ngành liên quan' opens
# the whole list ('hay' = 'hoặc'; a related-field tail is an equivalence tail).
EQUIVALENCE_TAIL = re.compile(
    r"\s*(?:[/,]\s*)?(?:(?:hoặc|hay|or)\s+)?"
    r"(?:(?:các|những|other|an?|the)\s+)*"
    r"(?:(?:công cụ|công nghệ|nền tảng|hệ thống|chuyên ngành|ngành|lĩnh vực|automation|"
    r"tools?|technolog(?:y|ies)|platforms?|systems?|frameworks?)\s+)*"
    r"(?:tương đương|tương tự|equivalent|similar|liên quan(?=\s*(?:khác\b|[.,;)]|$))"
    r"|related\s+(?:fields?|majors?|disciplines?))\b", re.I)


def open_choice_runs(text, ranges, opened):
    """Find the complete list modified by a trailing equivalence phrase.

    AND, prose and parentheses are scope boundaries. A parenthesized modifier
    immediately after a name modifies that name alone. An enclosing list may
    expand inside its parentheses, never into a neighbouring requirement.
    """
    runs = []
    for index in sorted(opened):
        _, b = ranges[index]
        tail = text[b:]
        # '(or equivalent)' is a local modifier rather than a list suffix.
        if re.match(r'\s*\(', tail) or not EQUIVALENCE_TAIL.match(tail):
            runs.append((index, index))
            continue
        left = index
        while left > 0:
            previous_end = ranges[left - 1][1]
            if previous_end > ranges[left][0]:
                break
            gap = text[previous_end:ranges[left][0]]
            if not CHOICE_BRIDGE.fullmatch(gap):
                break
            left -= 1
        runs.append((left, index))
    merged = []
    for left, right in sorted(runs):
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(right, merged[-1][1]))
        else:
            merged.append((left, right))
    return merged



def equivalence_phrase_only(text):
    """Discard grammatical alternatives, not named equivalence techniques."""
    value = text.strip(' .,:;()/-')
    if re.fullmatch(r'(?i)(?:(?:ở|tại|trong|at|in)\s+)?(?:vị trí|vai trò|roles?|positions?)\s+(?:tương đương|tương tự|similar|equivalent)',value):return True
    if re.fullmatch(r'(?i)(?:(?:các|những)\s+)?(?:(?:chuyên\s+)?ngành\s+)?liên quan(?:\s+khác)?|(?:an?\s+)?(?:other\s+)?related\s+(?:fields?|majors?|disciplines?)',value):return True
    match = EQUIVALENCE_TAIL.match(value)
    return bool(match and re.fullmatch(
        r'(?:(?:\s+)(?:tools?|technolog(?:y|ies)|platforms?|systems?|frameworks?|'
        r'công cụ|công nghệ|nền tảng|hệ thống))*\s*', value[match.end():], re.I))

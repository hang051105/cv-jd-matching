"""Bounded title syntax shared by JD clauses and CV headers; no alias invention."""
import re

HEAD = re.compile(r'(?i)^(?:developers?|engineers?|analysts?|architects?|administrators?|admins?|advis[oe]rs?|managers?|directors?|specialists?|consultants?|programmers?|testers?|scientists?|officers?|technicians?|lead|leader|kỹ sư|chuyên viên)$')
TOKEN = re.compile(r'[\w.+#-]+(?:/(?:developers?|engineers?|analysts?|programmers?|administrators?|testers?))?(?!\w)',re.I)
STOP = set('the experienced qualified as a an in for with using and or at to of experience experiences working serving functioning years year months month minimum least required requirement requirements position role proficient proficiency ability proven track record knowledge skills fulltime full-time commitment environment'.split())
STOP.update('kinh nghiệm năm tháng có vị trí vai trò làm việc tư duy trong tối thiểu ít nhất'.split())
STOP.update({'hoặc', 'hay', 'và'})
# 'các khóa Tester' names a course; the head is the course's subject, not a title.
COURSE_CUE = re.compile(r'(?:khóa|khoá|lớp|courses?)')
# 'Apple Developer Center/Console/Program' is a named product or programme.
PRODUCT_TAIL = re.compile(r'\s+(?:Center|Centre|Console|Portal|Program|Programme|Account|Kit|SDK|Tools?|'
                          r'Network|Community|Edition|Studio|Platform|Summit|Conference)\b')

ACCESS_ROLE_FIELD = re.compile(r'(?i)\b(?:rbac|access control|permissions?|authorization)\b'
                              r'[^;.!?\n]{0,80}\broles?\s*:?\s*$')
OWN_ROLE_SCOPE = re.compile(
    r'(?i)\b(?:kinh nghiệm\s+(?:làm việc\s+)?(?:(?:ở|tại|trong)\s+)?(?:các\s+)?(?:vị trí|vai trò)'
    r'|experience\s+(?:(?:working|serving|functioning)\s+)?(?:as|in)\s+(?:the\s+)?(?:roles?|positions?))'
    r'\b[^;.!?\n]{0,180}$')
ROLE_TITLE = re.compile(
    r'(?P<title>[A-Z][A-Za-z0-9+#.-]*(?:[ \t]+[A-Z][A-Za-z0-9+#.-]*){0,3})'
    r'(?=\s*(?:(?i:tương đương|equivalent|similar|hoặc|hay|or|and|và)\b|[,;/().]|$))')
ROLE_FRAGMENT = re.compile(
    r'(?i:\b(?:vị trí|vai trò|roles?|positions?))\s*:?\s*(?:(?i:an?)\s+)?'+ROLE_TITLE.pattern)


def role_list_operator(bridge):
    """A repeated position cue belongs to the next title, not the operator."""
    cue = r'(?:(?:vị trí|vai trò|roles?|positions?)\s*:?\s*(?:an?\s+)?)?'
    if re.fullmatch(r'(?i)\s*/\s*'+cue, bridge):return 'SLASH'
    if re.fullmatch(r'(?i)\s*(?:,\s*)?(?:or|hoặc|hay)\s*'+cue, bridge):return 'OR'
    if re.fullmatch(r'(?i)\s*,\s*'+cue, bridge):return 'COMMA'
    definition = re.fullmatch(r'\s*,\s*(?P<label>[^();\n]{2,80})\s*\(\s*', bridge)
    if definition and not re.search(
            r'(?i)\d|\b(?:experience|kinh nghiệm|knowledge|kiến thức|skills?|kỹ năng|khả năng|ability|'
            r'proficient|thành thạo|required|must|and|or|và|hoặc)\b', definition['label']):
        return 'COMMA'
    return None


def role_list_connector(text, previous_end, next_start):
    """Recognize a shared quantity's title list after a position cue.

    Commas alone do not decide AND/OR; callers must retain relation review.
    This does not decide taxonomy equivalence or expand ``similar`` roles.
    Offsets are local to the clause containing both titles.
    """
    bridge = text[previous_end:next_start]
    operator = role_list_operator(bridge)
    if bridge.rstrip().endswith('(') and not re.match(r'[A-Z][A-Z0-9]{1,6}\s*\)',text[next_start:]):
        return False
    if operator in ('OR', 'SLASH'):
        return True
    return bool(operator == 'COMMA' and re.search(
        r'(?i)\b(?:positions?|roles?|vị trí|vai trò|as)\s*:?[^.;\n]*$', text[:previous_end]))


def role_spans(text):
    """Keep specialty/seniority and slash compounds; conjunctions delimit roles.

    Head words supply type, never taxonomy equivalence or temporal eligibility.
    A bare lead verb is insufficient; lead generation is not a title.
    """
    tokens = list(TOKEN.finditer(text))
    spans = []
    for i, token in enumerate(tokens):
        pieces = token.group().rstrip('.').split('/')
        if not all(HEAD.fullmatch(p) for p in pieces):
            continue
        if re.search(r'(?i)\bto\s*$',text[:token.start()]):
            continue
        if token.group().casefold() in {'lead', 'leader'} and i == 0:
            continue
        left = i
        course = False
        while left and i-left < 7:
            previous = tokens[left-1]
            gap = text[previous.end():tokens[left].start()]
            word = previous.group().casefold()
            if word in STOP or word=='/' or any(c in gap for c in ',;:\n|()/') or re.fullmatch(r'\d+(?:years?|months?)', word):
                break
            if COURSE_CUE.fullmatch(previous.group()):
                course = left == i
                break
            # A lowercase accented word is Vietnamese prose ('đã được đào tạo'),
            # while Vietnamese title words before an English head are capitalized.
            if previous.group() == previous.group().lower() and re.search(r'[^\x00-\x7f]', word):
                break
            left -= 1
        if course:
            continue
        a, b = tokens[left].start(), token.end()-len(token.group())+len(token.group().rstrip('.'))
        title = text[a:b]
        if PRODUCT_TAIL.match(text, b):
            continue
        if ACCESS_ROLE_FIELD.search(text[:a]):
            continue
        explicit_role=bool(re.search(r'(?i)\b(?:vai trò|vị trí|roles?|positions?|as)\s*:?\s*(?:an?\s+)?$',text[:a]))
        if token.group().casefold() in {'lead', 'leader'} and left == i and not explicit_role:
            continue
        if re.search(r'(?i)\b(?:processes|time|citizens|college|knowledge|generation)\b', title) and not re.search(r'(?i)\bspecialist$', title):
            continue
        if spans and a <= spans[-1][1] and spans[-1][0] <= b:
            spans[-1] = min(a, spans[-1][0]), b
        else:
            spans.append((a, b))
    # A non-title specialization is explicitly named as a role only when the
    # source itself supplies "or a similar role". Keep that surface unresolved
    # unless the taxonomy independently recognizes it; do not alias analytics
    # to Analyst or turn an open role comparison into general career years.
    for match in re.finditer(
            r'(?i)\bexperience\s+in\s+(?P<title>[\w.+#-]+(?:\s+[\w.+#-]+){0,5}?)'
            r'\s+or\s+(?:a\s+)?(?:similar|related)\s+role\b', text):
        a, b = match.span('title')
        if not re.search(r'(?i)\b(?:and|with|years?|months?)\b', text[a:b]) and not any(
                a < end and start < b for start, end in spans):
            spans.append((a, b))
    for match in ROLE_FRAGMENT.finditer(text):
        a, b = match.span('title')
        if not OWN_ROLE_SCOPE.search(text[:a]) or ACCESS_ROLE_FIELD.search(text[:a]):continue
        current = match
        while current:
            a, b = current.span('title')
            end = a + len(text[a:b].rstrip('.'))
            if not any(a < right and left < end for left, right in spans):
                spans.append((a, end))
            # Slash/explicit OR keeps the source's typed list. A bare comma
            # may instead introduce an independent technology requirement.
            separator = re.match(r'(?i)\s*(?:/|(?:,\s*)?(?:or|hoặc|hay)\b)\s*'
                                 r'(?:(?:vị trí|vai trò|roles?|positions?)\s*:?\s*)?',text[b:])
            current = ROLE_TITLE.match(text, b+separator.end()) if separator else None
    return sorted(spans)

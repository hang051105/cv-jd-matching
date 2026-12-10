"""Separate cooperative predicates from the people they are performed with."""
import re
from dataclasses import dataclass
from app.services.role_spans import HEAD

POLICY='GENERAL_COLLABORATION_WITH_ROLE_CONTEXT_V1'
PREDICATE=re.compile(r'(?i)\b(?P<verb>work(?:ing|ed)?|collaborat(?:e|ing|ed)|cooperat(?:e|ing|ed)|phối hợp|hợp tác|làm việc)'
    r'(?:\s+(?:\w+ly|well|and|và|chặt chẽ|hiệu quả))*\s+(?:with|với)\s+')


@dataclass(frozen=True)
class InteractionFrame:
    prefix_start:int
    predicate_start:int
    predicate_end:int
    body_start:int
    body_end:int
    members:tuple[tuple[int,int],...]
    complete_list:bool
    suffix:tuple[int,int]|None=None

    def context_ranges(self):
        return [(self.prefix_start,self.predicate_end),
                *(([(self.body_start,self.body_end)]) if self.complete_list else self.members),
                *([self.suffix] if self.suffix else [])]


def _human_role(value, *, development_teams=False):
    if not value or len(value.split())>12 or re.search(r'\d|[;!?]|\b(?:use|using|used|must|should|have|has|is|are|biết|sử dụng)\b',value,re.I):return False
    if development_teams and re.search(r'(?i)\b(?:development|engineering|design|product|testing|QA)\s+teams?$',value):return True
    words=re.findall(r'[\w.+#-]+',value)
    return bool(words and (HEAD.fullmatch(words[-1]) or re.search(
        r'(?i)\b(?:designers?|colleagues?|team members?|lập trình viên|kỹ sư|nhà thiết kế|đồng nghiệp)\s*$',value)))


def interaction_frames(text, *, development_teams=False):
    result=[]
    for match in PREDICATE.finditer(text):
        # 'work with the role of X' / 'làm việc với vai trò X' names
        # the applicant's own position, not another person's role.
        if re.match(r'(?i)(?:vai trò|vị trí|(?:the\s+)?(?:role|position)\s+of)\b',text[match.end():]):continue
        prefix=text[:match.start()]
        if re.search(r'(?i)\b(?:not|never|không|chưa)\b[^.;\n]{0,35}$',prefix):continue
        end=len(text.rstrip(' .'))
        boundary=re.search(r'[;\n]|\.(?=\s|$)|\b(?:to|để|nhằm)\b',text[match.end():end],re.I)
        if boundary:end=match.end()+boundary.start()
        suffix=None
        preference=re.search(r'(?i)\s+(?:is (?:a plus|preferred|an advantage)|là (?:một )?(?:lợi thế|điểm cộng))\s*$',text[match.end():end])
        if preference:suffix=(match.end()+preference.start(),end);end=suffix[0]
        parts=[]
        separators=list(re.finditer(r',|\b(?:and|or|và|hoặc)\b',text[match.end():end],re.I))
        for a,b in zip([match.end(),*[match.end()+m.end() for m in separators]],
                       [*[match.end()+m.start() for m in separators],end]):
            a+=len(text[a:b])-len(text[a:b].lstrip());b=a+len(text[a:b].rstrip())
            if a<b:parts.append((a,b))
        members=tuple((a,b) for a,b in parts if _human_role(text[a:b],development_teams=development_teams))
        if not members:continue
        modality=re.search(r'(?i)\b(?:ability to|willing to|ready to|có khả năng|khả năng|sẵn sàng)\s*$',prefix)
        start=modality.start() if modality else match.start()
        result.append(InteractionFrame(start,match.start(),match.end(),match.end(),end,members,len(members)==len(parts),suffix))
    return result


def singular_role_title(value):
    value=re.sub(r'(?i)^(?:(?:other|the|các|những)\s+)+','',value.strip())
    # Only the title head is inflected; never strip a specialty or seniority.
    match=re.search(r'(?i)\b(developers|engineers|managers|designers|programmers|analysts|architects)\s*$',value)
    return value[:match.start()]+match[1][:-1] if match else value

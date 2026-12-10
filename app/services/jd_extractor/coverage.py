"""Diagnostic gaps, never turn arbitrary prose into technical requirements."""
import re

NAMES = re.compile(r'(?<![\w.+#])[A-Za-z][A-Za-z0-9.+#-]{2,}(?![\w+#])')
COMMON = {'and', 'the', 'with', 'etc', 'for', 'using', 'strong', 'good', 'experience',
          'knowledge', 'must', 'required', 'requirements', 'have', 'years', 'months',
          'proficient', 'working', 'ability', 'skills', 'minimum', 'least', 'preferred'}


def uncovered_names(text, mentions, base,noncriterion_ranges=()):
    covered = [(m.evidence.start-base, m.evidence.end-base) for m in mentions]
    covered.extend(noncriterion_ranges)
    return list(dict.fromkeys(match.group() for match in NAMES.finditer(text)
        if match.group().casefold().rstrip('.') not in COMMON
        and match.group().casefold().rstrip('.') not in ('e.g', 'i.e', 'v.v', 'ph.d')
        and (any(c.isupper() for c in match.group()[1:]) or any(c.isdigit() or c in '.+#' for c in match.group()))
        and not any(a <= match.start() and match.end() <= b for a,b in covered)))[:5]


def analyze_clause(text, base, mentions,noncriterion_ranges=()):
    """Account for mentions, quantities, operators and lexical scaffolding.

    Explained-token coverage is diagnostic, not semantic correctness. Return
    original offsets for every remaining phrase; never manufacture a concept.
    """
    from .constraints import DURATION, SCORE
    spans = []
    def add(a,b,reason):
        if a<b:
            spans.append(dict(start=base+a,end=base+b,text=text[a:b],reason=reason))
    for a,b in noncriterion_ranges:add(a,b,'NON_SCORING_POLICY')
    for m in mentions:
        a,b=m.evidence.start-base,m.evidence.end-base
        if 0<=a<b<=len(text): add(a,b,'MENTION')
    for pattern,reason in [(DURATION,'NUMERIC_CONSTRAINT'),
            (re.compile(r'(?i)\b(?:và|hoặc|hay|and|or|ít nhất|tối thiểu|at least|minimum|one of|một trong)\b|[/&,;()]'),'OPERATOR'),
            (re.compile(r'(?i)\b(?:có|cần|phải|kinh nghiệm|kiến thức|hiểu biết|am hiểu|về|với|trong|sử dụng|thành thạo|biết|tốt|must|have|with|in|of|using|experience|knowledge|proficient|strong|good|skills?|required|preferred)\b'),'CUE')]:
        for match in pattern.finditer(text):add(*match.span(),reason)
    # Score numbers are recognized only when attached to a detected test.
    for m in mentions:
        if m.entity_type=='CERTIFICATION':
            match=SCORE.match(text,m.evidence.end-base)
            if match:add(*match.span(),'NUMERIC_CONSTRAINT')
    tokens=list(re.finditer(r'\w+',text,re.UNICODE))
    meaningful=[t for t in tokens if any(c.isalpha() for c in t.group())]
    covered=[t for t in meaningful if any(s['start']<=base+t.start() and base+t.end()<=s['end'] for s in spans)]
    intervals=sorted((s['start']-base,s['end']-base) for s in spans)
    gaps=[];pos=0
    for a,b in [*intervals,(len(text),len(text))]:
        if a>pos:
            left=pos+len(text[pos:a])-len(text[pos:a].lstrip(' \t.,:;()/-'))
            right=a-(len(text[pos:a])-len(text[pos:a].rstrip(' \t.,:;()/-')))
            if left<right and any(c.isalpha() for c in text[left:right]):
                gaps.append(dict(start=base+left,end=base+right,text=text[left:right]))
        pos=max(pos,b)
    return dict(start=base,end=base+len(text),text=text,explained_spans=spans,
        uncovered_spans=gaps,token_count=len(meaningful),explained_tokens=len(covered),
        coverage=len(covered)/len(meaningful) if meaningful else 1.,policy='EXPLAINED_TOKEN_COVERAGE_V1')

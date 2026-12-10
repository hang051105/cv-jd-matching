"""Source spans excluded by the user-selected domain-knowledge scoring policy."""
import re

def ignored_regions(text,mentions,origin=0):
    patterns=(
        r'(?i)\b(?:(?:practical|strong|good|solid|basic|in-depth|working)\s+)*(?:knowledge|understanding)\s+(?:of|in|about)\s+[^.;\n]{1,100}?\b(?:industry|sector|domain)\b',
        r'(?i)\b(?:domain|industry)\s+knowledge\b[^.;\n]*',
        r'(?i)\b(?:kiến thức|hiểu biết|am hiểu)\s+(?:(?:về|trong|thuộc)\s+)?(?:nghiệp vụ|lĩnh vực|ngành)\s+[^.;\n]+',
    )
    regions=[]
    for pattern in patterns:
        for match in re.finditer(pattern,text):
            a,b=match.span()
            core_technology=any(a<=m.evidence.start-origin<b and m.entity_type=='TECHNICAL_SKILL' and m.concept_id
                and not re.search(r'(?i)\b(?:and|và)\s*$',text[a:m.evidence.start-origin]) for m in mentions)
            has_industry=any(a<=m.evidence.start-origin<b and m.entity_type=='INDUSTRY' and m.concept_id for m in mentions)
            if not has_industry and not re.search(r'(?i)\b(?:industry|sector|nghiệp vụ)\b',text[a:b]):
                # "Domain/field" alone is insufficient to classify an unknown
                # technical discipline as a non-scoring business industry.
                continue
            if core_technology and not has_industry:
                # "Knowledge of the Python domain" is still technical skill
                # evidence, not the business-industry scope excluded by policy.
                continue
            independent=re.search(r'(?i)(?:,|\b(?:and|và)\b)\s*(?=(?:có khả năng|biết|thành thạo|có kinh nghiệm|ability to|experience with|proficient|must)\b)',text[a:b])
            if independent:b=a+independent.start()
            # A separate, resolved technology following a conjunction remains
            # a real skill, even when the source flattened both conditions.
            for m in mentions:
                pos=m.evidence.start-origin
                if (a<pos<b and m.entity_type=='TECHNICAL_SKILL' and m.concept_id
                        and re.search(r'(?i)(?:\b(?:and|và)|,)\s*$',text[a:pos])):
                    b=min(b,pos)
            regions.append((a,b))
    # An explicitly typed industry also supplies context for a short knowledge
    # phrase without a repeated "industry" noun. Never infer it from employment.
    for m in mentions:
        if m.entity_type!='INDUSTRY' or not m.concept_id:continue
        a,b=m.evidence.start-origin,m.evidence.end-origin
        prefix=re.search(r'(?i)\b(?:(?:knowledge|understanding)\s+(?:of|in|about)|'
                         r'(?:kiến thức|hiểu biết|am hiểu)(?:\s+(?:cơ bản|chuyên sâu|tốt|sâu rộng|vững chắc|vững))?'
                         r'\s*(?:(?:về|trong|thuộc)\s+)?)\s*$',text[:a])
        if prefix:regions.append((prefix.start(),b))
        # A preposed industry is the subject of "banking domain knowledge".
        # Match only the adjacent predicate, not the rest of a mixed clause.
        suffix=re.match(r'(?i)\s+(?:(?:domain|industry)\s+)?(?:knowledge|understanding)\b',text[b:])
        if suffix:regions.append((a,b+suffix.end()))
    merged=[]
    for a,b in sorted(set(regions)):
        if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else:merged.append((a,b))
    return merged

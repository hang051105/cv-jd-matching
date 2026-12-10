"""Explicit human policies; source regions are preserved, never guessed scores."""
import re

IT=re.compile(r'(?i)\b(?:có\s+)?(?:(?:nền tảng\s+)?kiến thức(?:\s+(?:cơ bản|nền tảng|chung|tốt|vững chắc|vững)){0,3}\s+(?:về\s+)?'
              r'(?:công nghệ thông tin|CNTT)|(?:(?:basic|general|foundational|fundamental)\s+)?(?:knowledge|understanding)\s+(?:of|in|about)\s+(?:information technology|IT))\b'
              r'(?:\s*\(\s*IT\s*\))?')
COMPLIANCE=re.compile(r'(?i)\b(?:(?:tuyệt đối|luôn|cam kết|có ý thức)\s+){0,2}(?:tuân thủ|chấp hành)\s+(?:các\s+)?'
              r'(?:chính sách|quy định)(?:\s+(?:bảo mật|an toàn thông tin|công nghệ thông tin|CNTT|nội bộ)){0,3}\s+(?:(?:của|tại)\s+)?(?:công ty|doanh nghiệp|tổ chức)\b'
              r'|\b(?:comply|compliance|adhere)\s+(?:with|to)\s+(?:the\s+)?(?:company|corporate|organizational)\s+(?:security\s+)?(?:policies|rules|regulations)\b')
ENVIRONMENT=re.compile(r'(?i)\b(?:(?:đã\s+|từng\s+|các bạn\s+){0,2}làm(?:\s+việc)?\s+(?:trong|ở|các)\s+(?:các\s+)?môi trường\s+start[- ]?up|(?:worked|working|experience)\s+(?:in|at|with)\s+(?:an?\s+)?start[- ]?up(?:\s+(?:environment|compan(?:y|ies)))?)\b')

def regions(text,mentions,origin=0):
    result=[]
    for pattern,policy,kind in [(IT,'GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1','GENERAL_IT_KNOWLEDGE'),
                                (COMPLIANCE,'COMPANY_COMPLIANCE_NOT_SCORED_V1','COMPANY_COMPLIANCE'),
                                (ENVIRONMENT,'COMPANY_ENVIRONMENT_NOT_SCORED_V1','COMPANY_ENVIRONMENT')]:
        for match in pattern.finditer(text):
            a,b=match.span()
            if kind=='GENERAL_IT_KNOWLEDGE':
                short=re.search(r'(?i)\b(?:of|in|about)\s+(it)\b',text[a:b])
                if short and short.group(1)!='IT':continue
                if re.search(r'(?i)\d+(?:[.,]\d+)?\s*(?:years?|months?|năm|tháng)\s*$',text[:a]):continue
                tail=text[b:]
                # A following noun such as IT security is a specific object,
                # whereas a conjunction starts an independent retained skill.
                if tail.strip() and not re.match(r'(?i)\s*(?:[.,;:!?\n)]|$|\b(?:and|or|và|hoặc)\b)',tail):continue
            if any(m.concept_id and m.entity_type in ('TECHNICAL_SKILL','CERTIFICATION')
                   and a<m.evidence.end-origin and m.evidence.start-origin<b for m in mentions):continue
            result.append({'start':a,'end':b,'policy':policy,'kind':kind})
    return result

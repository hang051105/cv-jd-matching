"""Reviewed software classes and source-bound use; no similarity inference."""
import re
from dataclasses import dataclass

TOOL_CLASSES=frozenset(('Data Analysis Software','Financial Software','Accounting Software'))
POLICY='VERIFIED_SOFTWARE_CLASS_OR_PURPOSE_V1'

def usage_intent(text,start,end):
    before=re.split(r'[.;\n!?]',text[:start])[-1]
    objects=list(re.finditer(r'(?i)\b(?:develop(?:ed|ing)?|design(?:ed|ing)?|build(?:ing)?|built|create(?:d)?|phát triển|thiết kế|xây dựng)\b',before))
    uses=list(re.finditer(r'(?i)\b(?:use|used|using|sử dụng|dùng|knowledge of|experience with|proficient in|familiar with|biết|thành thạo|kinh nghiệm với|kiến thức về)\b',before))
    instrument=re.search(r'(?i)\b(?:with|bằng|với)\s*$',before)
    if objects and not instrument and (not uses or uses[-1].start()<objects[-1].start()):return False
    return not bool(re.match(r'(?i)\s+(?:development|engineering|architecture)\b',text[end:]))

def verified_class_audit(audit):
    """Only this reviewed class contract can widen exact-skill duration scope."""
    return bool(audit.atom and audit.atom.qualifier=='GENERIC_CAPABILITY'
        and audit.required_concept_label in TOOL_CLASSES
        and audit.authorities.get(audit.primary_candidate_mention_id)=='GROUP'
        and audit.taxonomy_relation_type=='GROUP_MEMBERSHIP'
        and audit.taxonomy_relation_direction in ('CLASSIFICATION','SOURCE_TOOL_PURPOSE')
        and 'EXPLICIT_TECHNOLOGY_GROUP_MEMBERSHIP' in audit.warnings)
MODIFIER=r'(?:phân tích dữ liệu|tài chính|kế toán)'
SOURCE=re.compile(rf'(?i)\b(?P<head>(?:các\s+)?(?:công cụ|phần mềm)(?:\s*(?:,|/|và)\s*(?:công cụ|phần mềm))?)\s+'
                  rf'(?P<first>{MODIFIER})(?:\s+(?:hoặc|hay|và)\s+(?P<second>(?:về\s+)?{MODIFIER}))?\b')

@dataclass(frozen=True)
class ClassFrame:
    start:int
    end:int
    canonical:str
    head_start:int
    head_end:int

    def proof(self,text,origin):
        return {'tool_class_policy':POLICY,'tool_class_head_text':text[self.head_start:self.head_end],
                'tool_class_head_start':origin+self.head_start,'tool_class_head_end':origin+self.head_end}

def source_frames(text):
    result=[]
    for m in SOURCE.finditer(text):
        for field in ('first','second'):
            if not m.group(field):continue
            modifier=re.sub(r'(?i)^về\s+','',m.group(field)).casefold()
            name={'phân tích dữ liệu':'Data Analysis Software','tài chính':'Financial Software','kế toán':'Accounting Software'}[modifier]
            # "Financial tools" may mean instruments, not software. Only the
            # explicit shared software head licenses that interpretation.
            if name!='Data Analysis Software' and 'phần mềm' not in m.group('head').casefold():continue
            a=m.start('head') if field=='first' else m.start(field)
            result.append(ClassFrame(a,m.end(field),name,*m.span('head')))
    return result

DATA_TASK=r'(?:phân tích\s+(?:dữ liệu|doanh thu)|trực quan hóa\s+dữ liệu|(?:perform\s+)?data\s+(?:analysis|analytics)|analy[sz](?:e|ed|ing)\s+(?:sales\s+)?data|analy[sz](?:e|ed|ing)\s+sales|visuali[sz](?:e|ed|ing)\s+data)'
ACCOUNTING_TASK=r'(?:hạch toán|ghi sổ|lập báo cáo tài chính|(?:prepare|preparing|create|creating)\s+financial reports|accounting|bookkeeping|financial reporting)'
FINANCE_TASK=rf'(?:{ACCOUNTING_TASK}|lập ngân sách|dự toán chi phí|budgeting|financial planning|financial forecasting)'
USE=r'(?:used|using|utili[sz]ed|sử dụng|dùng)'

def _scaffold(value):
    return not re.sub(r'(?i)\b(?:and|or|và|hoặc|the|an?|các|những|phần mềm|công cụ|software|tools?|advanced|nâng cao)\b|[\s,/&()+*-]','',value)

def _tool_prefix(ev,left,right,context):
    names=sorted({(m.evidence.start-ev.start,m.evidence.end-ev.start) for m in context.cv.mentions
                  if m.entity_type=='TECHNICAL_SKILL' and left<=m.evidence.start-ev.start<m.evidence.end-ev.start<=right},key=lambda v:(v[0],-v[1]))
    pos=left;seen=False
    for a,b in names:
        if a<pos:continue
        if not _scaffold(ev.text[pos:a]):break
        pos=b;seen=True
    return pos if seen else None

def purpose_proven(candidate,required_name,context):
    """A task must share an explicit tool-use predicate and owning CV source."""
    if context is None or candidate.assertion!='USED' or not context.local_use(candidate):return False
    task=DATA_TASK if required_name=='Data Analysis Software' else ACCOUNTING_TASK if required_name=='Accounting Software' else FINANCE_TASK
    forward=re.compile(rf'(?i)\b{USE}\s+(?P<tools>[^.;\n]{{1,100}}?)\s+(?:(?:to|for|để|nhằm)\s+)?{task}\b')
    reverse=re.compile(rf'(?i)\b{task}\b[^.;\n]{{0,70}}?\s+(?:using|with|bằng|với)\s+(?P<tools>[^.;\n]{{1,100}})')
    for owner in context.owners[candidate.id]:
        if owner not in context.usage_facts:continue
        for ev in context.facts[owner].evidence:
            a,b=candidate.evidence.start-ev.start,candidate.evidence.end-ev.start
            if not 0<=a<b<=len(ev.text):continue
            for pattern in (forward,reverse):
                for match in pattern.finditer(ev.text):
                    left,right=match.span('tools')
                    if candidate.entity_type=='CAPABILITY':
                        if ('CV_NARRATIVE_EVIDENCE' in candidate.detection_reasons
                                and _scaffold(ev.text[left:right])
                                and re.search(r'(?i)\b(?:software|tools?|phần mềm|công cụ)\b',ev.text[left:right])):return True
                        continue
                    end=_tool_prefix(ev,left,right,context)
                    if end is None:continue
                    if pattern is forward and not _scaffold(ev.text[end:right]):continue
                    if left<=a and b<=end:return True
    return False

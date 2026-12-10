"""Approved quantified degree OR experience policy; no general cross-type OR."""
import re
from app.domain.requirement import RequirementExpression

POLICY='DEGREE_OR_DURATION_MAX_EXPERIENCE_V1'
EQUIVALENT_EXPERIENCE = (
    r'(?:equivalent|comparable|relevant|tương đương)\s+'
    r'(?:(?:hands-on|real-world)\s+experience(?!\s+(?:in|within|with|as|at)\b)'
    r'|(?:(?:professional|work)\s+)?(?:experience|kinh nghiệm))'
)
UNQUANTIFIED = re.compile(
    rf'(?i)\b(?:(?:or|hoặc)\s+(?:(?:an?|the)\s+)?(?:{EQUIVALENT_EXPERIENCE}|kinh nghiệm\s+tương đương)'
    rf'|(?:though|although)\s+{EQUIVALENT_EXPERIENCE}\s+is\s+(?:welcomed|accepted))\b')

def unquantified_alternative(atom):
    return atom.category=='experience' and not atom.mention_ids and atom.experience_constraint is None and atom.unsupported_scope is None and atom.resolution_status=='RESOLVED' and any(UNQUANTIFIED.search(e.text) and re.search(r'(?i)\b(?:degree|đại học|cao đẳng|bachelor|master|phd)\b',e.text) for e in atom.evidence)

def degree_experience_boundary(text, duration_start):
    before=text[:duration_start]
    if not re.search(r'(?i)\b(?:degree|diploma|đại học|cao đẳng|bachelor|master|phd)\b',before):return None
    joins=list(re.finditer(r'(?i)\b(?:or|hoặc|hay)\b',before))
    if not joins:return None
    join=joins[-1]
    if not re.fullmatch(r'[\s,(]*(?:(?:at least|minimum|ít nhất|tối thiểu|có)\s*)?',before[join.end():],re.I):return None
    return join

def approved_choice(node,atoms,mentions):
    if node.type!='ANY_OF' or len(node.children)!=2:return False
    def rows(n):
        if n.type=='ATOM':return [atoms[n.atom_id]] if n.atom_id in atoms else []
        if n.type not in ('ALL_OF','ANY_OF','OPEN_ANY_OF'):return []
        return [a for c in n.children for a in rows(c)]
    branches=[rows(c) for c in node.children]
    if not all(branches) or any(a.unsupported_scope for b in branches for a in b):return False
    def education(b):
        return all(a.category=='education' and a.mention_ids and all(mentions[m].entity_type in ('DEGREE','MAJOR') for m in a.mention_ids) for a in b) and any(mentions[m].entity_type=='DEGREE' for a in b for m in a.mention_ids)
    def duration(b):return all(a.category=='experience' and (a.experience_constraint is not None or unquantified_alternative(a)) for a in b)
    return (education(branches[0]) and duration(branches[1])) or (duration(branches[0]) and education(branches[1]))

def group_choice(text,atoms,mentions):
    edu=[a for a in atoms if a.category=='education'];exp=[a for a in atoms if a.category=='experience' and a.experience_constraint]
    if not edu or not exp or len(edu)+len(exp)!=len(atoms):return None
    from app.services.jd_extractor.constraints import duration_matches
    quantities=duration_matches(text)
    if not quantities:return None
    join=degree_experience_boundary(text,quantities[0].start())
    if join is None:return None
    origins=[e.start for a in atoms for e in a.evidence if e.text==text]
    if not origins:return None
    boundary=min(origins)+join.start(); mm={m.id:m for m in mentions}
    if any(mm[i].evidence.end>boundary for a in edu for i in a.mention_ids):return None
    from app.services.jd_extractor.expressions import build_expression,group_education_conditions
    def branch(rows,source):
        ranges=[]
        for a in rows:
            ev=[mm[i].evidence for i in a.mention_ids]
            ranges.append((min((e.start for e in ev),default=0),max((e.end for e in ev),default=0)))
        # Education grouping uses the original clause coordinate domain.
        n=build_expression(source,rows,ranges)
        return group_education_conditions(n,rows,mentions) if all(a.category=='education' for a in rows) else n
    # Give education atoms evidence in the shortened branch domain only for
    # grouping; persisted atoms and raw evidence remain unchanged.
    edu_text=text[:join.start()].rstrip();origin=min(origins)
    temporary=[a.model_copy(update={'evidence':[e.model_copy(update={'text':edu_text,'end':origin+len(edu_text)}) for e in a.evidence]}) for a in edu]
    left=branch(temporary,edu_text)
    right=RequirementExpression(type='ATOM',atom_id=exp[0].id) if len(exp)==1 else None
    if right is None:return None
    result=RequirementExpression(type='ANY_OF',children=[left,right],source_text=text)
    return result if approved_choice(result,{a.id:a for a in atoms},mm) else None

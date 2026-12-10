"""Partition conjunctions only; never turn cross-category OR into AND."""
from app.domain.requirement import RequirementClause,RequirementExpression
from .structure import stable_id

def partition_clauses(clauses,atoms,review_items):
    atom_map={a.id:a for a in atoms}
    def categories(node):
        return {atom_map[node.atom_id].category} if node.type=='ATOM' else set().union(*(categories(c) for c in node.children))
    def conjuncts(node):
        return [child for c in node.children for child in conjuncts(c)] if node.type=='ALL_OF' else [node]
    output=[]
    pending_sources = {r.source_id for r in review_items if r.mandatory and not r.resolved
                       and not r.message.startswith(('RECRUITER_CONFIRMATION_REQUIRED', 'AMBIGUOUS_INTERPRETATION:'))}
    for clause in clauses:
        if clause.id in pending_sources or clause.requiredness not in ('REQUIRED','PREFERRED') or len(categories(clause.expression))<=1:
            output.append(clause);continue
        parts=conjuncts(clause.expression)
        if any(len(categories(p))!=1 for p in parts):
            output.append(clause);continue
        groups={}
        for part in parts:
            category=next(iter(categories(part)))
            groups.setdefault(category,[]).append(part)
        for category,children in groups.items():
            expression=children[0] if len(children)==1 else RequirementExpression(type='ALL_OF',children=children,source_text=clause.expression.source_text)
            output.append(RequirementClause(id=stable_id('clause',clause.id,'category',category.value),scope=clause.scope,requiredness=clause.requiredness,importance=clause.importance,expression=expression,evidence=clause.evidence))
    return output

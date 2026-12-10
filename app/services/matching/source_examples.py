"""JD-local examples prove their owner only through approved, locally used CV names."""
import re
from .concepts import Link

POLICY='JD_SOURCE_EXAMPLE_LOCAL_USAGE_V1'


def example_links(atom,target,mentions,ctx,jd,concepts):
    # Binding a field duration to an example needs its own temporal proof.
    if (atom.category!='technical' or atom.skill_duration or atom.numeric_constraint
            or atom.experience_constraint or atom.unsupported_scope
            or atom.qualifier not in ('NORMAL','GENERIC_CAPABILITY')):
        return []
    from app.services.illustrative_scope import illustrative_relation
    examples={}
    for clause in jd.requirement_clauses:
        def leaves(node):
            return [node.atom_id] if node.type=='ATOM' else [i for c in node.children for i in leaves(c)]
        if atom.id not in leaves(clause.expression):continue
        for ev in clause.evidence:
            local=[m for m in mentions.values() if ev.start<=m.evidence.start and m.evidence.end<=ev.end]
            relation=illustrative_relation(ev.text,local,ev.start)
            if not relation or relation['owner_id']!=target.id:continue
            # Using a named product does not prove a task involving it,
            # nor another independently named process after the examples.
            if re.search(r'(?i)\b(?:install(?:ation|ed|ing)?|configur(?:e|ed|ing|ation)|'
                r'design(?:ed|ing)?|optimi[sz](?:e|ed|ing|ation)|implement(?:ation|ed|ing)?|'
                r'build|built|troubleshoot(?:ing)?|debug(?:ging)?|tune|maintain|deploy(?:ment|ed|ing)?|secure|monitor|audit|migrate|develop(?:ed|ing|ment)?|manage|administer|'
                r'cài đặt|cấu hình|thiết kế|tối ưu|triển khai|xây dựng|phát triển|vận hành)'
                r'\b|\b(?:và|and|including)\s+(?:(?:các|the)\s+)?(?:quy trình|process(?:es)?|schema|query)\b',ev.text):continue
            for mid in relation['argument_ids']:
                concept=concepts.approved(mentions[mid])
                if concept:examples[concept['concept_id']]=mid
    if not examples:return []
    links=[]
    for candidate in ctx.cv.mentions:
        if candidate.entity_type!='TECHNICAL_SKILL' or candidate.assertion!='USED' or not ctx.local_use(candidate):continue
        approved=concepts.approved(candidate)
        if not approved or approved['concept_id'] not in examples:continue
        # This is a source association, not concept identity or a taxonomy edge.
        links.append(Link(candidate,'GROUP',relation_type='JD_EXAMPLE',
            relation_direction='JD_SOURCE_EXAMPLE',
            relation_path=(target.id,examples[approved['concept_id']])))
    return links

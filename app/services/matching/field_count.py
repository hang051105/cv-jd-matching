"""One field per source group; examples need actual locally owned usage."""
from app.domain.matching import RequirementMatch
from app.services.counted_fields import POLICY,field_groups
from .concepts import Link
from .policy import STATUS_ORDER,ASSERTION_ORDER,skill_status


def match_fields(expression,identifier,atoms,mentions,ctx,concepts,audit):
    try:groups=field_groups(expression,atoms,mentions)
    except ValueError:
        audit.warnings.append('COUNT_SCOPE_UNSUPPORTED')
        return RequirementMatch(requirement_id=identifier,status='UNKNOWN')
    if not groups or expression.accepted_concept_ids:
        audit.warnings.append('COUNT_SCOPE_UNSUPPORTED')
        return RequirementMatch(requirement_id=identifier,status='UNKNOWN')
    def identity(cid):
        seen={cid};pending=[cid]
        while pending:
            for other in concepts.graph.equivalent.get(pending.pop(),()):
                if other not in seen:seen.add(other);pending.append(other)
        return min(seen)
    selected={}
    for candidate in ctx.cv.mentions:
        if candidate.entity_type!='TECHNICAL_SKILL':continue
        concept=concepts.approved(candidate)
        if not concept:continue
        cid=identity(concept['concept_id']);edges={}
        status=skill_status(candidate,Link(candidate,'EXACT',True),equivalent=True,used_is_local=ctx.local_use(candidate))
        if status=='MISSING':continue
        exact=candidate.normalization_method in ('EXACT','ALIAS','RECRUITER_SELECTED')
        if not exact:status='UNKNOWN'
        for group in groups:
            direct=sorted(c for c in group['heads'] if identity(c)==cid)
            examples=sorted(c for c in group['examples'] if identity(c)==cid)
            if direct:edges[group['id']]=('DIRECT_FIELD',direct[0])
            elif examples and candidate.assertion in ('USED','UNKNOWN'):
                basis='JD_EXAMPLE_USED' if exact and candidate.assertion=='USED' and ctx.local_use(candidate) else 'JD_EXAMPLE_USAGE_UNVERIFIED'
                edges[group['id']]=(basis,examples[0])
        if not edges:continue
        priority=(STATUS_ORDER[status],ASSERTION_ORDER[candidate.assertion.value],candidate.evidence.start,candidate.id)
        if cid not in selected or priority<selected[cid]['priority']:
            selected[cid]=dict(candidate=candidate,status=status,edges=edges,priority=priority)
    # Augmenting paths preserve prior, better evidence while finding maximum
    # distinct coverage. One concept cannot fill two fields via repeated aliases.
    assigned={}
    def assign(cid,seen):
        for gid in sorted(selected[cid]['edges'],key=int):
            if gid in seen:continue
            seen.add(gid)
            if gid not in assigned or assign(assigned[gid],seen):
                assigned[gid]=cid;return True
        return False
    for cid in sorted(selected,key=lambda c:selected[c]['priority']):assign(cid,set())
    rows=[];chosen=[]
    for gid,cid in sorted(assigned.items(),key=lambda item:int(item[0])):
        item=selected[cid];candidate=item['candidate'];basis,target=item['edges'][gid]
        facts=sorted(f for f in ctx.owners[candidate.id] if f in ctx.usage_facts)
        rows.append(dict(group_id=gid,concept_id=cid,mention_id=candidate.id,status=item['status'],
                         required_concept_id=target,basis=basis,usage_fact_id=facts[0] if facts else ''))
        chosen.append(candidate)
    audit.warnings.append(POLICY);audit.count_candidates=rows
    audit.assertions={c.id:c.assertion.value for c in chosen}
    audit.authorities={c.id:c.normalization_method.value if c.normalization_method in ('EXACT','ALIAS','RECRUITER_SELECTED') else 'UNRESOLVED' for c in chosen}
    satisfied=sum(r['status']=='SATISFIED' for r in rows)
    status='SATISFIED' if satisfied>=expression.min_count else 'UNKNOWN' if any(r['status']=='UNKNOWN' for r in rows) else 'PARTIAL' if rows else 'MISSING'
    facts,evidence=ctx.references(chosen)
    return RequirementMatch(requirement_id=identifier,status=status,candidate_mention_ids=[c.id for c in chosen],
                            candidate_fact_ids=facts,evidence=evidence)

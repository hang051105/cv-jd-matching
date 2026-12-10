"""Source-verified field groups for the user-approved used-example policy.

Uses existing AST/metadata types. Flat concept counts keep their old contract.
"""
POLICY = 'COUNTED_FIELDS_USED_EXAMPLES_V1'


def field_groups(expression, atoms, mentions):
    if all(child.type=='ATOM' for child in expression.children):return None
    from app.services.jd_extractor.relations import counted_source_members
    source=expression.source_text or ''
    referenced=[leaf.atom_id for child in expression.children for leaf in
                (child.children if child.type=='ANY_OF' else [child]) if leaf.type=='ATOM']
    origins={e.start for aid in referenced if aid in atoms for e in atoms[aid].evidence if e.text==source}
    if len(origins)!=1:raise ValueError('Field count needs one canonical source origin')
    origin=next(iter(origins))
    protected=[(mentions[mid].evidence.start-origin,mentions[mid].evidence.end-origin)
               for aid in referenced if aid in atoms for mid in atoms[aid].mention_ids if mid in mentions]
    counted=counted_source_members(source,protected)
    if not counted or counted[0]!=expression.min_count or len(counted[1])!=len(expression.children):
        raise ValueError('Grouped count needs its complete, matching source list')
    groups=[]
    for index,(child,(left,right)) in enumerate(zip(expression.children,counted[1])):
        leaves=child.children if child.type=='ANY_OF' else [child]
        if child.type not in ('ATOM','ANY_OF') or not leaves or any(c.type!='ATOM' for c in leaves):
            raise ValueError('Field alternatives must be a closed list of atomic technical evidence')
        heads=set();examples=set()
        for leaf in leaves:
            atom=atoms.get(leaf.atom_id)
            if (not atom or atom.category!='technical' or len(atom.mention_ids)!=1
                    or atom.numeric_constraint or atom.skill_duration or atom.experience_constraint
                    or atom.unsupported_scope or atom.qualifier not in ('NORMAL','EXAMPLE')):
                raise ValueError('Field count cannot discard a scoped constraint or custom criterion')
            mention=mentions.get(atom.mention_ids[0])
            if (not mention or mention.entity_type!='TECHNICAL_SKILL' or not mention.concept_id
                    or mention.normalization_method not in ('EXACT','ALIAS','RECRUITER_SELECTED')):
                raise ValueError('Field evidence needs an approved technical concept')
            origins={e.start for e in atom.evidence if e.text==source}
            if len(origins)!=1:raise ValueError('Field source must retain its canonical clause evidence')
            origin=next(iter(origins));a=mention.evidence.start-origin;b=mention.evidence.end-origin
            if not left<=a<b<=right or source[a:b]!=mention.surface:
                raise ValueError('Field member/evidence mismatch')
            nested=source[left:a].count('(')>source[left:a].count(')')
            (examples if nested else heads).add(mention.concept_id)
        if not heads:raise ValueError('A field group must retain its own named head')
        groups.append({'id':str(index),'heads':heads,'examples':examples-heads})
    return groups
